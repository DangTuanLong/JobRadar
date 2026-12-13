package com.jobradar.app.data.remote.dto

import com.jobradar.app.domain.model.CitedFeedbackItem
import com.jobradar.app.domain.model.InterviewSession
import com.jobradar.app.domain.model.InterviewSessionStatus
import com.jobradar.app.domain.model.InterviewTurn
import com.jobradar.app.domain.model.InterviewTurnRole
import com.jobradar.app.domain.model.PillarEvaluationDetail
import com.jobradar.app.domain.model.RubricBreakdown
import com.jobradar.app.domain.model.RubricPillarRationales
import com.jobradar.app.domain.model.SummaryFeedback
import com.jobradar.app.domain.model.TurnFeedback
import com.jobradar.app.domain.model.TurnScoreHint
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class CreateInterviewSessionRequestDto(
    @SerialName("match_id")
    val matchId: String? = null,
    @SerialName("job_posting_id")
    val jobPostingId: String? = null,
    @SerialName("total_turns")
    val totalTurns: Int = 5,
    @SerialName("force_new")
    val forceNew: Boolean = false,
)

@Serializable
data class SubmitInterviewTurnRequestDto(
    @SerialName("answer_text")
    val answerText: String,
    @SerialName("input_mode")
    val inputMode: String = "text",
)

@Serializable
data class TurnFeedbackDto(
    @SerialName("score_hint") val scoreHint: String = "partial",
    @SerialName("key_takeaway") val keyTakeaway: String = "",
    @SerialName("demonstrated_proof") val demonstratedProof: String? = null,
    @SerialName("missing_mechanics") val missingMechanics: String? = null,
    @SerialName("reference_anchor") val referenceAnchor: String? = null,
)

@Serializable
data class RubricBreakdownDto(
    val fundamentals: Int = 0,
    @SerialName("project_depth") val projectDepth: Int = 0,
    val communication: Int = 0,
)

@Serializable
data class PillarEvaluationDetailDto(
    val score: Int = 0,
    val rationale: String? = null,
    @SerialName("cited_turns") val citedTurns: List<Int>? = null,
    @SerialName("turn_quotes") val turnQuotes: List<String>? = null,
)

@Serializable
data class RubricPillarRationalesDto(
    val fundamentals: PillarEvaluationDetailDto? = null,
    @SerialName("project_depth") val projectDepth: PillarEvaluationDetailDto? = null,
    val communication: PillarEvaluationDetailDto? = null,
)

@Serializable
data class CitedFeedbackItemDto(
    val claim: String? = null,
    @SerialName("cited_turns") val citedTurns: List<Int>? = null,
    val evidence: String? = null,
    @SerialName("target_context") val targetContext: String? = null,
)

@Serializable
data class SummaryFeedbackDto(
    val strengths: List<String> = emptyList(),
    val improvements: List<String> = emptyList(),
    @SerialName("recommended_topics") val recommendedTopics: List<String> = emptyList(),
    @SerialName("pillar_rationales") val pillarRationales: RubricPillarRationalesDto? = null,
    @SerialName("cited_strengths") val citedStrengths: List<CitedFeedbackItemDto>? = null,
    @SerialName("cited_improvements") val citedImprovements: List<CitedFeedbackItemDto>? = null,
)

@Serializable
data class InterviewTurnDto(
    val id: String = "",
    @SerialName("session_id")
    val sessionId: String = "",
    @SerialName("turn_number")
    val turnNumber: Int = 1,
    val role: String = "interviewer",
    val content: String = "",
    @SerialName("target_skill")
    val targetSkill: String? = null,
    @SerialName("turn_feedback")
    val turnFeedback: TurnFeedbackDto? = null,
    @SerialName("created_at")
    val createdAt: String? = null,
)

@Serializable
data class InterviewSessionDto(
    val id: String = "",
    @SerialName("user_id")
    val userId: String = "",
    @SerialName("profile_id")
    val profileId: String = "",
    @SerialName("match_id")
    val matchId: String? = null,
    @SerialName("job_posting_id")
    val jobPostingId: String? = null,
    @SerialName("company_name")
    val companyName: String? = null,
    @SerialName("job_title")
    val jobTitle: String? = null,
    val status: String = "IN_PROGRESS",
    @SerialName("total_turns")
    val totalTurns: Int = 5,
    @SerialName("current_turn")
    val currentTurn: Int = 1,
    @SerialName("focus_areas")
    val focusAreas: List<String> = emptyList(),
    @SerialName("overall_score")
    val overallScore: Int? = null,
    @SerialName("rubric_breakdown")
    val rubricBreakdown: RubricBreakdownDto? = null,
    @SerialName("summary_feedback")
    val summaryFeedback: SummaryFeedbackDto? = null,
    val turns: List<InterviewTurnDto> = emptyList(),
)

@Serializable
data class SseTokenPayloadDto(
    val delta: String = "",
)

@Serializable
data class SseTurnCompletePayloadDto(
    @SerialName("turn_number")
    val turnNumber: Int = 1,
    @SerialName("next_question")
    val nextQuestion: String = "",
    @SerialName("target_skill")
    val targetSkill: String? = null,
    @SerialName("turn_feedback")
    val turnFeedback: TurnFeedbackDto? = null,
    @SerialName("is_final_turn")
    val isFinalTurn: Boolean = false,
)

@Serializable
data class SseEvaluationPayloadDto(
    @SerialName("overall_score")
    val overallScore: Int = 0,
    @SerialName("rubric_breakdown")
    val rubricBreakdown: RubricBreakdownDto = RubricBreakdownDto(),
    @SerialName("summary_feedback")
    val summaryFeedback: SummaryFeedbackDto = SummaryFeedbackDto(),
)

@Serializable
data class SseDonePayloadDto(
    @SerialName("session_status")
    val sessionStatus: String = "IN_PROGRESS",
)

@Serializable
data class SseErrorPayloadDto(
    val code: String = "INTERVIEW_STREAM_FAILED",
    val message: String = "",
)

fun String.toInterviewSessionStatus(): InterviewSessionStatus = when (trim().uppercase()) {
    "COMPLETED" -> InterviewSessionStatus.COMPLETED
    "ABANDONED" -> InterviewSessionStatus.ABANDONED
    else -> InterviewSessionStatus.IN_PROGRESS
}

fun String.toInterviewTurnRole(): InterviewTurnRole = when (trim().lowercase()) {
    "candidate" -> InterviewTurnRole.CANDIDATE
    else -> InterviewTurnRole.INTERVIEWER
}

fun TurnFeedbackDto.toDomain(): TurnFeedback = TurnFeedback(
    scoreHint = when (scoreHint.trim().lowercase()) {
        "good" -> TurnScoreHint.GOOD
        "weak" -> TurnScoreHint.WEAK
        else -> TurnScoreHint.PARTIAL
    },
    keyTakeaway = keyTakeaway.trim(),
    demonstratedProof = demonstratedProof?.trim()?.takeIf { it.isNotEmpty() },
    missingMechanics = missingMechanics?.trim()?.takeIf { it.isNotEmpty() },
    referenceAnchor = referenceAnchor?.trim()?.takeIf { it.isNotEmpty() },
)

fun RubricBreakdownDto.toDomain(): RubricBreakdown = RubricBreakdown(
    fundamentals = fundamentals.coerceIn(0, 100),
    projectDepth = projectDepth.coerceIn(0, 100),
    communication = communication.coerceIn(0, 100),
)

fun PillarEvaluationDetailDto.toDomain(): PillarEvaluationDetail = PillarEvaluationDetail(
    score = score.coerceIn(0, 100),
    rationale = rationale?.trim().orEmpty(),
    citedTurns = citedTurns.orEmpty().filter { it > 0 }.distinct(),
    turnQuotes = turnQuotes.orEmpty().mapNotNull { it.trim().takeIf(String::isNotEmpty) },
)

fun RubricPillarRationalesDto.toDomain(): RubricPillarRationales = RubricPillarRationales(
    fundamentals = fundamentals?.toDomain() ?: PillarEvaluationDetail(),
    projectDepth = projectDepth?.toDomain() ?: PillarEvaluationDetail(),
    communication = communication?.toDomain() ?: PillarEvaluationDetail(),
)

fun CitedFeedbackItemDto.toDomain(): CitedFeedbackItem? {
    val cleanClaim = claim?.trim().orEmpty()
    if (cleanClaim.isEmpty()) return null
    return CitedFeedbackItem(
        claim = cleanClaim,
        citedTurns = citedTurns.orEmpty().filter { it > 0 }.distinct(),
        evidence = evidence?.trim().orEmpty(),
        targetContext = targetContext?.trim().orEmpty(),
    )
}

fun SummaryFeedbackDto.toDomain(): SummaryFeedback = SummaryFeedback(
    strengths = strengths.map { it.trim() }.filter { it.isNotEmpty() },
    improvements = improvements.map { it.trim() }.filter { it.isNotEmpty() },
    recommendedTopics = recommendedTopics.map { it.trim() }.filter { it.isNotEmpty() },
    pillarRationales = pillarRationales?.toDomain(),
    citedStrengths = citedStrengths.orEmpty().mapNotNull { it.toDomain() },
    citedImprovements = citedImprovements.orEmpty().mapNotNull { it.toDomain() },
)

fun InterviewTurnDto.toDomain(): InterviewTurn = InterviewTurn(
    id = id,
    sessionId = sessionId,
    turnNumber = turnNumber,
    role = role.toInterviewTurnRole(),
    content = content,
    targetSkill = targetSkill?.trim()?.takeIf { it.isNotEmpty() },
    turnFeedback = turnFeedback?.toDomain(),
    createdAt = createdAt,
)

fun InterviewSessionDto.toDomain(): InterviewSession = InterviewSession(
    id = id,
    userId = userId,
    profileId = profileId,
    matchId = matchId,
    jobPostingId = jobPostingId,
    companyName = companyName?.trim()?.takeIf { it.isNotEmpty() },
    jobTitle = jobTitle?.trim()?.takeIf { it.isNotEmpty() },
    status = status.toInterviewSessionStatus(),
    totalTurns = totalTurns,
    currentTurn = currentTurn,
    focusAreas = focusAreas.map { it.trim() }.filter { it.isNotEmpty() },
    overallScore = overallScore?.coerceIn(0, 100),
    rubricBreakdown = rubricBreakdown?.toDomain(),
    summaryFeedback = summaryFeedback?.toDomain(),
    turns = turns.map { it.toDomain() },
)
