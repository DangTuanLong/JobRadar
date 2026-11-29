package com.jobradar.app.ui.interview

import androidx.annotation.StringRes
import com.jobradar.app.R
import com.jobradar.app.core.network.NetworkErrorCodes
import com.jobradar.app.domain.model.InterviewSession
import com.jobradar.app.domain.model.InterviewSessionStatus
import com.jobradar.app.domain.model.InterviewStreamEvent
import com.jobradar.app.domain.model.InterviewTurnRole
import com.jobradar.app.domain.model.RubricBreakdown
import com.jobradar.app.domain.model.SummaryFeedback
import com.jobradar.app.domain.model.TurnFeedback

data class InterviewMessageItem(
    val id: String,
    val turnNumber: Int,
    val role: InterviewTurnRole,
    val content: String,
    val targetSkill: String? = null,
    val turnFeedback: TurnFeedback? = null,
    val isStreaming: Boolean = false,
)

sealed interface InterviewPhase {
    data object Loading : InterviewPhase
    data object Active : InterviewPhase
    data object Completed : InterviewPhase
    data class Error(
        @param:StringRes val messageRes: Int,
        val debugDetail: String? = null,
    ) : InterviewPhase
}

data class InterviewUiState(
    val companyName: String = "",
    val jobTitle: String = "",
    val phase: InterviewPhase = InterviewPhase.Loading,
    val sessionId: String? = null,
    val totalTurns: Int = 5,
    val currentTurn: Int = 1,
    val focusAreas: List<String> = emptyList(),
    val messages: List<InterviewMessageItem> = emptyList(),
    val draftAnswer: String = "",
    val usedVoiceForDraft: Boolean = false,
    val isStreamingReply: Boolean = false,
    @param:StringRes val streamErrorRes: Int? = null,
    val streamErrorDetail: String? = null,
    val overallScore: Int? = null,
    val rubricBreakdown: RubricBreakdown? = null,
    val summaryFeedback: SummaryFeedback? = null,
) {
    val canSubmitAnswer: Boolean
        get() = phase == InterviewPhase.Active &&
            !isStreamingReply &&
            draftAnswer.trim().length >= 2
}

@StringRes
fun mapInterviewErrorRes(code: String, @StringRes fallbackRes: Int): Int = when (code) {
    NetworkErrorCodes.NETWORK_ERROR,
    NetworkErrorCodes.TIMEOUT,
    -> R.string.auth_error_network

    "AI_RATE_LIMITED" -> R.string.interview_error_rate_limited
    "SESSION_ALREADY_COMPLETED" -> R.string.interview_error_already_completed
    else -> fallbackRes
}

fun InterviewSession.toInterviewUiState(
    fallbackCompany: String,
    fallbackJobTitle: String,
): InterviewUiState {
    val loadedMessages = turns.map { turn ->
        InterviewMessageItem(
            id = turn.id.ifBlank { "turn-${turn.turnNumber}-${turn.role.name}" },
            turnNumber = turn.turnNumber,
            role = turn.role,
            content = turn.content,
            targetSkill = turn.targetSkill,
            turnFeedback = turn.turnFeedback,
        )
    }
    val nextPhase = when (status) {
        InterviewSessionStatus.COMPLETED -> InterviewPhase.Completed
        InterviewSessionStatus.IN_PROGRESS,
        InterviewSessionStatus.ABANDONED,
        -> InterviewPhase.Active
    }
    return InterviewUiState(
        companyName = companyName ?: fallbackCompany,
        jobTitle = jobTitle ?: fallbackJobTitle,
        phase = nextPhase,
        sessionId = id,
        totalTurns = totalTurns,
        currentTurn = currentTurn,
        focusAreas = focusAreas,
        messages = loadedMessages,
        overallScore = overallScore,
        rubricBreakdown = rubricBreakdown,
        summaryFeedback = summaryFeedback,
    )
}

fun InterviewUiState.reduceStreamEvent(
    event: InterviewStreamEvent,
    candidateId: String,
    streamingReplyId: String,
    originalAnswer: String,
    usedVoice: Boolean,
): InterviewUiState = when (event) {
    is InterviewStreamEvent.Token -> copy(
        messages = messages.map { item ->
            if (item.id == streamingReplyId) item.copy(content = item.content + event.delta) else item
        },
    )

    is InterviewStreamEvent.TurnComplete -> copy(
        messages = messages.map { item ->
            when (item.id) {
                candidateId -> item.copy(turnFeedback = event.turnFeedback)
                streamingReplyId -> item.copy(
                    turnNumber = event.turnNumber,
                    content = event.nextQuestion.ifBlank { item.content },
                    targetSkill = if (event.isFinalTurn) null else event.targetSkill,
                    isStreaming = false,
                )
                else -> item
            }
        },
        currentTurn = event.turnNumber.coerceAtMost(totalTurns),
        isStreamingReply = false,
    )

    is InterviewStreamEvent.Evaluation -> copy(
        phase = InterviewPhase.Completed,
        isStreamingReply = false,
        overallScore = event.overallScore,
        rubricBreakdown = event.rubricBreakdown,
        summaryFeedback = event.summaryFeedback,
    )

    is InterviewStreamEvent.Done -> copy(
        phase = if (event.sessionStatus == InterviewSessionStatus.COMPLETED) {
            InterviewPhase.Completed
        } else {
            phase
        },
        isStreamingReply = false,
    )

    is InterviewStreamEvent.Error -> copy(
        messages = messages.filterNot { it.id == candidateId || it.id == streamingReplyId },
        draftAnswer = draftAnswer.ifBlank { originalAnswer },
        usedVoiceForDraft = usedVoice,
        isStreamingReply = false,
        streamErrorRes = mapInterviewErrorRes(event.code, R.string.interview_error_stream),
        streamErrorDetail = event.message,
    )
}
