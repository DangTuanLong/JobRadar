package com.jobradar.app.data.remote.dto

import com.jobradar.app.domain.model.CandidateSourceType
import com.jobradar.app.domain.model.CompanySourceType
import com.jobradar.app.domain.model.KeyClaim
import com.jobradar.app.domain.model.MatchExplanationDetails
import com.jobradar.app.domain.model.PillarExplanation
import com.jobradar.app.domain.model.PillarExplanations
import com.jobradar.app.domain.model.SkillAssessment
import com.jobradar.app.domain.model.SkillMatchStatus
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * Wire DTOs matching Backend `backend/app/schemas/match_explainability.py` (v1.2).
 */
@Serializable
data class PillarExplanationDto(
    val score: Int = 0,
    @SerialName("positive_factors") val positiveFactors: String? = null,
    @SerialName("limiting_factors") val limitingFactors: String? = null,
    @SerialName("source_tags") val sourceTags: List<String>? = null,
)

@Serializable
data class PillarExplanationsDto(
    val skills: PillarExplanationDto? = null,
    val experience: PillarExplanationDto? = null,
    val projects: PillarExplanationDto? = null,
)

@Serializable
data class SkillAssessmentDto(
    @SerialName("skill_name") val skillName: String? = null,
    val status: String? = null,
    @SerialName("candidate_source_type") val candidateSourceType: String? = null,
    @SerialName("candidate_source_label") val candidateSourceLabel: String? = null,
    @SerialName("candidate_source_url") val candidateSourceUrl: String? = null,
    @SerialName("candidate_proof") val candidateProof: String? = null,
    @SerialName("company_source_type") val companySourceType: String? = null,
    @SerialName("company_source_label") val companySourceLabel: String? = null,
    @SerialName("company_source_url") val companySourceUrl: String? = null,
    @SerialName("company_requirement_proof") val companyRequirementProof: String? = null,
    @SerialName("fit_rationale") val fitRationale: String? = null,
    @SerialName("grounding_verified") val groundingVerified: Boolean = false,
)

@Serializable
data class KeyClaimDto(
    val claim: String? = null,
    @SerialName("candidate_cite") val candidateCite: String? = null,
    @SerialName("company_cite") val companyCite: String? = null,
)

@Serializable
data class MatchExplanationDetailsDto(
    @SerialName("pillar_explanations") val pillarExplanations: PillarExplanationsDto? = null,
    @SerialName("skill_assessments") val skillAssessments: List<SkillAssessmentDto>? = null,
    @SerialName("key_claims") val keyClaims: List<KeyClaimDto>? = null,
)

fun PillarExplanationDto.toDomain(): PillarExplanation = PillarExplanation(
    score = score.coerceIn(0, 100),
    positiveFactors = positiveFactors?.trim().orEmpty(),
    limitingFactors = limitingFactors?.trim()?.takeIf { it.isNotEmpty() },
    sourceTags = sourceTags.orEmpty().mapNotNull { it.trim().takeIf(String::isNotEmpty) },
)

fun PillarExplanationsDto.toDomain(): PillarExplanations = PillarExplanations(
    skills = skills?.toDomain() ?: PillarExplanation(),
    experience = experience?.toDomain() ?: PillarExplanation(),
    projects = projects?.toDomain() ?: PillarExplanation(),
)

fun SkillAssessmentDto.toDomain(): SkillAssessment? {
    val cleanName = skillName?.trim().orEmpty()
    if (cleanName.isEmpty()) return null
    return SkillAssessment(
        skillName = cleanName,
        status = SkillMatchStatus.fromWireValue(status.orEmpty()),
        candidateSourceType = CandidateSourceType.fromWireValue(candidateSourceType.orEmpty()),
        candidateSourceLabel = candidateSourceLabel?.trim().orEmpty(),
        candidateSourceUrl = candidateSourceUrl?.trim()?.takeIf { it.isNotEmpty() },
        candidateProof = candidateProof?.trim().orEmpty(),
        companySourceType = CompanySourceType.fromWireValue(companySourceType.orEmpty()),
        companySourceLabel = companySourceLabel?.trim().orEmpty(),
        companySourceUrl = companySourceUrl?.trim()?.takeIf { it.isNotEmpty() },
        companyRequirementProof = companyRequirementProof?.trim().orEmpty(),
        fitRationale = fitRationale?.trim().orEmpty(),
        groundingVerified = groundingVerified,
    )
}

fun KeyClaimDto.toDomain(): KeyClaim? {
    val cleanClaim = claim?.trim().orEmpty()
    if (cleanClaim.isEmpty()) return null
    return KeyClaim(
        claim = cleanClaim,
        candidateCite = candidateCite?.trim().orEmpty(),
        companyCite = companyCite?.trim().orEmpty(),
    )
}

fun MatchExplanationDetailsDto.toDomain(): MatchExplanationDetails = MatchExplanationDetails(
    pillarExplanations = pillarExplanations?.toDomain(),
    skillAssessments = skillAssessments.orEmpty().mapNotNull { it.toDomain() },
    keyClaims = keyClaims.orEmpty().mapNotNull { it.toDomain() },
)
