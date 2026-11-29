package com.jobradar.app.domain.model

enum class InterviewSessionStatus {
    IN_PROGRESS,
    COMPLETED,
    ABANDONED,
}

enum class InterviewTurnRole {
    INTERVIEWER,
    CANDIDATE,
}

enum class InterviewInputMode(val wireValue: String) {
    VOICE("voice"),
    TEXT("text"),
}

enum class TurnScoreHint {
    GOOD,
    PARTIAL,
    WEAK,
}

data class TurnFeedback(
    val scoreHint: TurnScoreHint,
    val keyTakeaway: String,
)

data class RubricBreakdown(
    val fundamentals: Int,
    val projectDepth: Int,
    val communication: Int,
)

data class SummaryFeedback(
    val strengths: List<String>,
    val improvements: List<String>,
    val recommendedTopics: List<String>,
)

data class InterviewTurn(
    val id: String,
    val sessionId: String,
    val turnNumber: Int,
    val role: InterviewTurnRole,
    val content: String,
    val targetSkill: String?,
    val turnFeedback: TurnFeedback?,
    val createdAt: String?,
)

data class InterviewSession(
    val id: String,
    val userId: String,
    val profileId: String,
    val matchId: String?,
    val jobPostingId: String?,
    val companyName: String?,
    val jobTitle: String?,
    val status: InterviewSessionStatus,
    val totalTurns: Int,
    val currentTurn: Int,
    val focusAreas: List<String>,
    val overallScore: Int?,
    val rubricBreakdown: RubricBreakdown?,
    val summaryFeedback: SummaryFeedback?,
    val turns: List<InterviewTurn>,
)

sealed interface InterviewStreamEvent {
    data class Token(
        val delta: String,
    ) : InterviewStreamEvent

    data class TurnComplete(
        val turnNumber: Int,
        val nextQuestion: String,
        val targetSkill: String?,
        val turnFeedback: TurnFeedback?,
        val isFinalTurn: Boolean,
    ) : InterviewStreamEvent

    data class Evaluation(
        val overallScore: Int,
        val rubricBreakdown: RubricBreakdown,
        val summaryFeedback: SummaryFeedback,
    ) : InterviewStreamEvent

    data class Done(
        val sessionStatus: InterviewSessionStatus,
    ) : InterviewStreamEvent

    data class Error(
        val code: String,
        val message: String,
    ) : InterviewStreamEvent
}
