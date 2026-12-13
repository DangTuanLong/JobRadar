package com.jobradar.app.data.remote.dto

import com.jobradar.app.domain.model.BulletSection
import com.jobradar.app.domain.model.CvTailorSuggestion
import com.jobradar.app.domain.model.GroundedBulletRewrite
import com.jobradar.app.domain.model.ProjectUpgradeSuggestion
import com.jobradar.app.domain.model.TailorEvidenceSource
import com.jobradar.app.domain.model.TailorJdSourceType
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import java.util.Locale

@Serializable
data class TailorCvRequestDto(
    val language: String = "auto",
    @SerialName("focus_skills") val focusSkills: List<String> = emptyList(),
    @SerialName("force_refresh") val forceRefresh: Boolean = false,
)

@Serializable
data class GroundedBulletRewriteDto(
    val section: String = "experience",
    @SerialName("original_text") val originalText: String = "",
    @SerialName("rewritten_text") val rewrittenText: String = "",
    @SerialName("highlighted_keywords") val highlightedKeywords: List<String> = emptyList(),
    @SerialName("evidence_source") val evidenceSource: String = "cv",
    @SerialName("evidence_ref") val evidenceRef: String = "",
    @SerialName("evidence_excerpt") val evidenceExcerpt: String = "",
    @SerialName("grounding_verified") val groundingVerified: Boolean = false,
    @SerialName("jd_source_type") val jdSourceType: String? = null,
    @SerialName("jd_requirement_target") val jdRequirementTarget: String? = null,
    @SerialName("improvement_rationale") val improvementRationale: String? = null,
)

@Serializable
data class ProjectUpgradeSuggestionDto(
    val title: String = "",
    @SerialName("target_skills") val targetSkills: List<String> = emptyList(),
    val description: String = "",
    @SerialName("reference_repo") val referenceRepo: String? = null,
    @SerialName("estimated_effort") val estimatedEffort: String? = null,
    @SerialName("company_gap_rationale") val companyGapRationale: String? = null,
)

@Serializable
data class TailorCvResponseDto(
    @SerialName("match_id") val matchId: String,
    @SerialName("company_name") val companyName: String = "",
    @SerialName("job_title") val jobTitle: String = "",
    @SerialName("rewritten_bullets") val rewrittenBullets: List<GroundedBulletRewriteDto> = emptyList(),
    @SerialName("project_recommendations")
    val projectRecommendations: List<ProjectUpgradeSuggestionDto> = emptyList(),
)

fun GroundedBulletRewriteDto.toDomain(): GroundedBulletRewrite = GroundedBulletRewrite(
    section = when (section.trim().lowercase(Locale.ROOT)) {
        "project" -> BulletSection.PROJECT
        "summary" -> BulletSection.SUMMARY
        else -> BulletSection.EXPERIENCE
    },
    originalText = originalText,
    rewrittenText = rewrittenText,
    highlightedKeywords = highlightedKeywords,
    evidenceSource = when (evidenceSource.trim().lowercase(Locale.ROOT)) {
        "github_repo" -> TailorEvidenceSource.GITHUB_REPO
        else -> TailorEvidenceSource.CV
    },
    evidenceRef = evidenceRef,
    evidenceExcerpt = evidenceExcerpt,
    groundingVerified = groundingVerified,
    jdSourceType = TailorJdSourceType.fromWireValue(jdSourceType.orEmpty()),
    jdRequirementTarget = jdRequirementTarget?.trim().orEmpty(),
    improvementRationale = improvementRationale?.trim().orEmpty(),
)

fun ProjectUpgradeSuggestionDto.toDomain(): ProjectUpgradeSuggestion = ProjectUpgradeSuggestion(
    title = title,
    targetSkills = targetSkills,
    description = description,
    referenceRepo = referenceRepo,
    estimatedEffort = estimatedEffort,
    companyGapRationale = companyGapRationale?.trim().orEmpty(),
)

fun TailorCvResponseDto.toDomain(): CvTailorSuggestion = CvTailorSuggestion(
    matchId = matchId,
    companyName = companyName,
    jobTitle = jobTitle,
    rewrittenBullets = rewrittenBullets.map { it.toDomain() },
    projectRecommendations = projectRecommendations.map { it.toDomain() },
)
