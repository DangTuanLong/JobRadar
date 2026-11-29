package com.jobradar.app.data.remote.sse

import com.jobradar.app.core.config.AppConfig
import com.jobradar.app.core.network.NetworkErrorCodes
import com.jobradar.app.domain.model.InterviewInputMode
import com.jobradar.app.domain.model.InterviewSessionStatus
import com.jobradar.app.domain.model.InterviewStreamEvent
import com.jobradar.app.domain.model.TurnScoreHint
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.TimeUnit

class InterviewSseClientTest {

    private val json = Json {
        ignoreUnknownKeys = true
        explicitNulls = false
    }

    @Test
    fun parseInterviewSseEvent_decodesTokenTurnCompleteEvaluationDoneAndError() {
        val token = parseInterviewSseEvent(
            type = "token",
            data = """{"delta":"Trong dự án JobRadar,\n"}""",
            json = json,
        )
        assertEquals(InterviewStreamEvent.Token("Trong dự án JobRadar,\n"), token)

        val turnComplete = parseInterviewSseEvent(
            type = "turn_complete",
            data = """{"turn_number":2,"next_question":"Bạn xử lý backpressure thế nào?","target_skill":"Coroutines Flow","turn_feedback":{"score_hint":"good","key_takeaway":"Rõ ràng"},"is_final_turn":false}""",
            json = json,
        ) as InterviewStreamEvent.TurnComplete
        assertEquals(2, turnComplete.turnNumber)
        assertEquals("Coroutines Flow", turnComplete.targetSkill)
        assertEquals(TurnScoreHint.GOOD, turnComplete.turnFeedback?.scoreHint)
        assertEquals(false, turnComplete.isFinalTurn)

        val evaluation = parseInterviewSseEvent(
            type = "evaluation",
            data = """{"overall_score":84,"rubric_breakdown":{"fundamentals":85,"project_depth":86,"communication":80},"summary_feedback":{"strengths":["Nền tảng tốt"],"improvements":["Bổ sung test"],"recommended_topics":["Hilt"]}}""",
            json = json,
        ) as InterviewStreamEvent.Evaluation
        assertEquals(84, evaluation.overallScore)
        assertEquals(86, evaluation.rubricBreakdown.projectDepth)
        assertEquals(listOf("Hilt"), evaluation.summaryFeedback.recommendedTopics)

        val done = parseInterviewSseEvent(
            type = "done",
            data = """{"session_status":"COMPLETED"}""",
            json = json,
        )
        assertEquals(InterviewStreamEvent.Done(InterviewSessionStatus.COMPLETED), done)

        val error = parseInterviewSseEvent(
            type = "error",
            data = """{"code":"INTERVIEW_STREAM_FAILED","message":"Lỗi luồng AI"}""",
            json = json,
        )
        assertEquals(InterviewStreamEvent.Error("INTERVIEW_STREAM_FAILED", "Lỗi luồng AI"), error)

        val malformed = parseInterviewSseEvent(type = "token", data = "{bad json", json = json)
        assertTrue(malformed is InterviewStreamEvent.Error)
        assertEquals(
            NetworkErrorCodes.PARSE_ERROR,
            (malformed as InterviewStreamEvent.Error).code,
        )

        assertNull(parseInterviewSseEvent(type = "unknown_event", data = "{}", json = json))
    }

    @Test
    fun streamTurn_readsLiveSseFramesFromMockWebServer() = runTest {
        val server = MockWebServer()
        server.start()
        try {
            val ssePayload = buildString {
                append("event: token\n")
                append("""data: {"delta":"Rất tốt! "}""" + "\n\n")
                append("event: token\n")
                append("""data: {"delta":"Câu tiếp theo?"}""" + "\n\n")
                append("event: turn_complete\n")
                append("""data: {"turn_number":2,"next_question":"Rất tốt! Câu tiếp theo?","target_skill":"Hilt","turn_feedback":{"score_hint":"good","key_takeaway":"Ổn"},"is_final_turn":false}""" + "\n\n")
                append("event: done\n")
                append("""data: {"session_status":"IN_PROGRESS"}""" + "\n\n")
            }
            server.enqueue(
                MockResponse()
                    .setResponseCode(200)
                    .setHeader("Content-Type", "text/event-stream; charset=utf-8")
                    .setBody(ssePayload),
            )

            val sseClient = InterviewSseClient(
                sseOkHttpClient = OkHttpClient.Builder()
                    .readTimeout(0, TimeUnit.MILLISECONDS)
                    .build(),
                json = json,
                appConfig = AppConfig(
                    supabaseUrl = "https://example.supabase.co",
                    supabasePublishableKey = "pk",
                    apiBaseUrl = server.url("/api/v1/").toString(),
                ),
            )

            val events = sseClient.streamTurn(
                sessionId = "sess-1",
                answerText = "Tôi dùng StateFlow.",
                inputMode = InterviewInputMode.VOICE,
            ).toList()

            assertEquals(4, events.size)
            assertEquals(InterviewStreamEvent.Token("Rất tốt! "), events[0])
            assertEquals(InterviewStreamEvent.Token("Câu tiếp theo?"), events[1])
            assertTrue(events[2] is InterviewStreamEvent.TurnComplete)
            assertEquals(InterviewStreamEvent.Done(InterviewSessionStatus.IN_PROGRESS), events[3])

            val recorded = server.takeRequest()
            assertEquals("/api/v1/interviews/sessions/sess-1/turns/stream", recorded.path)
            assertTrue(recorded.body.readUtf8().contains(""""input_mode":"voice""""))
        } finally {
            server.shutdown()
        }
    }

    @Test
    fun streamTurn_mapsHttp400JsonErrorEnvelopeToErrorEvent() = runTest {
        val server = MockWebServer()
        server.start()
        try {
            server.enqueue(
                MockResponse()
                    .setResponseCode(400)
                    .setHeader("Content-Type", "application/json")
                    .setBody("""{"success":false,"data":null,"error":{"code":"SESSION_ALREADY_COMPLETED","message":"Phiên đã kết thúc"}}"""),
            )

            val sseClient = InterviewSseClient(
                sseOkHttpClient = OkHttpClient.Builder()
                    .readTimeout(0, TimeUnit.MILLISECONDS)
                    .build(),
                json = json,
                appConfig = AppConfig(
                    supabaseUrl = "https://example.supabase.co",
                    supabasePublishableKey = "pk",
                    apiBaseUrl = server.url("/api/v1/").toString(),
                ),
            )

            val events = sseClient.streamTurn(
                sessionId = "sess-done",
                answerText = "Trả lời trễ",
                inputMode = InterviewInputMode.TEXT,
            ).toList()

            assertEquals(1, events.size)
            val err = events[0] as InterviewStreamEvent.Error
            assertEquals("SESSION_ALREADY_COMPLETED", err.code)
        } finally {
            server.shutdown()
        }
    }
}
