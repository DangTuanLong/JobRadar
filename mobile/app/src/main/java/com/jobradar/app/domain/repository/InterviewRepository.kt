package com.jobradar.app.domain.repository

import com.jobradar.app.core.network.AppResult
import com.jobradar.app.domain.model.InterviewInputMode
import com.jobradar.app.domain.model.InterviewSession
import com.jobradar.app.domain.model.InterviewStreamEvent
import kotlinx.coroutines.flow.Flow

interface InterviewRepository {
    suspend fun createSession(
        matchId: String?,
        jobPostingId: String? = null,
        totalTurns: Int = 5,
        forceNew: Boolean = false,
    ): AppResult<InterviewSession>

    suspend fun getSession(sessionId: String): AppResult<InterviewSession>

    fun streamTurn(
        sessionId: String,
        answerText: String,
        inputMode: InterviewInputMode,
    ): Flow<InterviewStreamEvent>
}
