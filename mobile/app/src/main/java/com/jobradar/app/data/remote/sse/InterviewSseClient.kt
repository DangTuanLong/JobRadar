package com.jobradar.app.data.remote.sse

import com.jobradar.app.core.config.AppConfig
import com.jobradar.app.core.network.ApiResponse
import com.jobradar.app.core.network.NetworkConstants
import com.jobradar.app.core.network.NetworkErrorCodes
import com.jobradar.app.core.network.SSE_CLIENT_QUALIFIER
import com.jobradar.app.data.remote.dto.SseDonePayloadDto
import com.jobradar.app.data.remote.dto.SseErrorPayloadDto
import com.jobradar.app.data.remote.dto.SseEvaluationPayloadDto
import com.jobradar.app.data.remote.dto.SseTokenPayloadDto
import com.jobradar.app.data.remote.dto.SseTurnCompletePayloadDto
import com.jobradar.app.data.remote.dto.SubmitInterviewTurnRequestDto
import com.jobradar.app.data.remote.dto.toDomain
import com.jobradar.app.data.remote.dto.toInterviewSessionStatus
import com.jobradar.app.domain.model.InterviewInputMode
import com.jobradar.app.domain.model.InterviewStreamEvent
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.sse.EventSource
import okhttp3.sse.EventSourceListener
import okhttp3.sse.EventSources
import java.io.IOException
import java.util.concurrent.atomic.AtomicBoolean
import java.util.logging.Level
import java.util.logging.Logger
import javax.inject.Inject
import javax.inject.Named
import javax.inject.Singleton

private const val EVENT_TOKEN = "token"
private const val EVENT_TURN_COMPLETE = "turn_complete"
private const val EVENT_EVALUATION = "evaluation"
private const val EVENT_DONE = "done"
private const val EVENT_ERROR = "error"
private const val DEFAULT_SSE_ERROR_CODE = "INTERVIEW_STREAM_FAILED"

private val logger = Logger.getLogger("InterviewSseClient")

fun parseInterviewSseEvent(
    type: String?,
    data: String,
    json: Json,
): InterviewStreamEvent? {
    val cleanType = type?.trim()?.lowercase().orEmpty()
    if (cleanType.isEmpty() || data.isBlank()) return null

    return try {
        when (cleanType) {
            EVENT_TOKEN -> {
                val dto = json.decodeFromString<SseTokenPayloadDto>(data)
                if (dto.delta.isEmpty()) null else InterviewStreamEvent.Token(delta = dto.delta)
            }

            EVENT_TURN_COMPLETE -> {
                val dto = json.decodeFromString<SseTurnCompletePayloadDto>(data)
                InterviewStreamEvent.TurnComplete(
                    turnNumber = dto.turnNumber,
                    nextQuestion = dto.nextQuestion,
                    targetSkill = dto.targetSkill?.trim()?.takeIf { it.isNotEmpty() },
                    turnFeedback = dto.turnFeedback?.toDomain(),
                    isFinalTurn = dto.isFinalTurn,
                )
            }

            EVENT_EVALUATION -> {
                val dto = json.decodeFromString<SseEvaluationPayloadDto>(data)
                InterviewStreamEvent.Evaluation(
                    overallScore = dto.overallScore.coerceIn(0, 100),
                    rubricBreakdown = dto.rubricBreakdown.toDomain(),
                    summaryFeedback = dto.summaryFeedback.toDomain(),
                )
            }

            EVENT_DONE -> {
                val dto = json.decodeFromString<SseDonePayloadDto>(data)
                InterviewStreamEvent.Done(
                    sessionStatus = dto.sessionStatus.toInterviewSessionStatus(),
                )
            }

            EVENT_ERROR -> {
                val dto = json.decodeFromString<SseErrorPayloadDto>(data)
                InterviewStreamEvent.Error(
                    code = dto.code.ifBlank { DEFAULT_SSE_ERROR_CODE },
                    message = dto.message,
                )
            }

            else -> null
        }
    } catch (e: Exception) {
        logger.log(Level.WARNING, "Failed to parse SSE event type=$cleanType", e)
        InterviewStreamEvent.Error(
            code = NetworkErrorCodes.PARSE_ERROR,
            message = e.message ?: "Malformed SSE payload.",
        )
    }
}

@Singleton
class InterviewSseClient @Inject constructor(
    @param:Named(SSE_CLIENT_QUALIFIER)
    private val sseOkHttpClient: OkHttpClient,
    private val json: Json,
    private val appConfig: AppConfig,
) {
    fun streamTurn(
        sessionId: String,
        answerText: String,
        inputMode: InterviewInputMode,
    ): Flow<InterviewStreamEvent> = callbackFlow {
        val terminated = AtomicBoolean(false)
        val payloadJson = json.encodeToString(
            SubmitInterviewTurnRequestDto(
                answerText = answerText,
                inputMode = inputMode.wireValue,
            ),
        )
        val request = Request.Builder()
            .url("${appConfig.normalizedApiBaseUrl}interviews/sessions/$sessionId/turns/stream")
            .post(payloadJson.toRequestBody(NetworkConstants.JSON_MEDIA_TYPE.toMediaType()))
            .header("Accept", "text/event-stream")
            .header("Cache-Control", "no-cache")
            .build()

        val listener = object : EventSourceListener() {
            override fun onEvent(
                eventSource: EventSource,
                id: String?,
                type: String?,
                data: String,
            ) {
                val parsed = parseInterviewSseEvent(type = type, data = data, json = json) ?: return
                trySend(parsed)
                if (parsed is InterviewStreamEvent.Done || parsed is InterviewStreamEvent.Error) {
                    if (terminated.compareAndSet(false, true)) {
                        close()
                    }
                }
            }

            override fun onClosed(eventSource: EventSource) {
                if (terminated.compareAndSet(false, true)) {
                    close()
                }
            }

            override fun onFailure(
                eventSource: EventSource,
                t: Throwable?,
                response: Response?,
            ) {
                if (!terminated.compareAndSet(false, true)) return
                val errorEvent = mapFailureToErrorEvent(t = t, response = response)
                logger.log(
                    Level.WARNING,
                    "Interview SSE stream failed code=${errorEvent.code}",
                    t,
                )
                trySend(errorEvent)
                close()
            }
        }

        val eventSource = EventSources.createFactory(sseOkHttpClient)
            .newEventSource(request = request, listener = listener)

        awaitClose {
            terminated.set(true)
            eventSource.cancel()
        }
    }

    private fun mapFailureToErrorEvent(
        t: Throwable?,
        response: Response?,
    ): InterviewStreamEvent.Error {
        if (response != null && !response.isSuccessful) {
            val rawBody = runCatching { response.body.string() }.getOrNull().orEmpty()
            val envelope = runCatching {
                json.decodeFromString<ApiResponse<JsonElement>>(rawBody)
            }.getOrNull()
            val apiError = envelope?.error
            if (apiError != null) {
                return InterviewStreamEvent.Error(
                    code = apiError.code.ifBlank { "HTTP_${response.code}" },
                    message = apiError.message,
                )
            }
            return InterviewStreamEvent.Error(
                code = "HTTP_${response.code}",
                message = response.message.ifBlank { "HTTP ${response.code}" },
            )
        }
        val code = if (t is IOException) NetworkErrorCodes.NETWORK_ERROR else DEFAULT_SSE_ERROR_CODE
        return InterviewStreamEvent.Error(
            code = code,
            message = t?.message ?: "SSE connection interrupted.",
        )
    }
}
