package com.jobradar.app.data.repository

import com.jobradar.app.core.network.AppResult
import com.jobradar.app.core.network.safeApiCall
import com.jobradar.app.data.remote.JobRadarApiService
import com.jobradar.app.data.remote.dto.CreateInterviewSessionRequestDto
import com.jobradar.app.data.remote.dto.toDomain
import com.jobradar.app.data.remote.sse.InterviewSseClient
import com.jobradar.app.domain.model.InterviewInputMode
import com.jobradar.app.domain.model.InterviewSession
import com.jobradar.app.domain.model.InterviewStreamEvent
import com.jobradar.app.domain.repository.InterviewRepository
import kotlinx.coroutines.flow.Flow
import kotlinx.serialization.json.Json
import javax.inject.Inject
import javax.inject.Singleton

@Singleton
class InterviewRepositoryImpl @Inject constructor(
    private val apiService: JobRadarApiService,
    private val sseClient: InterviewSseClient,
    private val json: Json,
) : InterviewRepository {

    override suspend fun createSession(
        matchId: String?,
        jobPostingId: String?,
        totalTurns: Int,
        forceNew: Boolean,
    ): AppResult<InterviewSession> =
        when (
            val result = safeApiCall(json) {
                apiService.createInterviewSession(
                    CreateInterviewSessionRequestDto(
                        matchId = matchId,
                        jobPostingId = jobPostingId,
                        totalTurns = totalTurns,
                        forceNew = forceNew,
                    ),
                )
            }
        ) {
            is AppResult.Success -> AppResult.Success(result.data.toDomain())
            is AppResult.Error -> result
        }

    override suspend fun getSession(sessionId: String): AppResult<InterviewSession> =
        when (val result = safeApiCall(json) { apiService.getInterviewSession(sessionId) }) {
            is AppResult.Success -> AppResult.Success(result.data.toDomain())
            is AppResult.Error -> result
        }

    override fun streamTurn(
        sessionId: String,
        answerText: String,
        inputMode: InterviewInputMode,
    ): Flow<InterviewStreamEvent> = sseClient.streamTurn(
        sessionId = sessionId,
        answerText = answerText,
        inputMode = inputMode,
    )
}
