package com.jobradar.app.data.remote.dto

import com.jobradar.app.domain.model.CandidateProfile
import com.jobradar.app.domain.model.CandidateProfileUpdate
import com.jobradar.app.domain.model.EnrichmentSummary
import com.jobradar.app.domain.model.ExperienceItem
import com.jobradar.app.domain.model.ExperienceType
import com.jobradar.app.domain.model.ExternalLinks
import com.jobradar.app.domain.model.GitHubRepoSummary
import com.jobradar.app.domain.model.SkillCategory
import com.jobradar.app.domain.model.SkillEvidenceItem
import com.jobradar.app.domain.model.SkillEvidenceSourceType
import com.jobradar.app.domain.model.SkillItem
import com.jobradar.app.domain.model.SkillLevel
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * Wire DTOs matching Backend `backend/app/schemas/profile.py`.
 */
@Serializable
data class SkillEvidenceItemDto(
    @SerialName("source_type") val sourceType: String? = null,
    @SerialName("source_label") val sourceLabel: String? = null,
    @SerialName("source_url") val sourceUrl: String? = null,
    @SerialName("proof_excerpt") val proofExcerpt: String? = null,
)

@Serializable
data class GitHubRepoSummaryDto(
    val name: String? = null,
    @SerialName("html_url") val htmlUrl: String? = null,
    val language: String? = null,
    val stars: Int = 0,
    val topics: List<String>? = null,
    val description: String? = null,
    @SerialName("readme_excerpt") val readmeExcerpt: String? = null,
)

@Serializable
data class SkillItemDto(
    val name: String,
    val category: String = SkillCategory.OTHER.wireValue,
    val level: String = SkillLevel.INTERMEDIATE.wireValue,
    @SerialName("verified_by") val verifiedBy: List<String> = emptyList(),
    @SerialName("level_rationale") val levelRationale: String? = null,
    @SerialName("evidence_items") val evidenceItems: List<SkillEvidenceItemDto>? = null,
)

@Serializable
data class ExperienceItemDto(
    val title: String,
    val organization: String? = null,
    @SerialName("item_type") val itemType: String = ExperienceType.WORK.wireValue,
    val duration: String? = null,
    val description: String? = null,
    val technologies: List<String> = emptyList(),
)

@Serializable
data class ExternalLinksDto(
    val github: String? = null,
    val portfolio: String? = null,
    val linkedin: String? = null,
    val other: List<String> = emptyList(),
)

@Serializable
data class EnrichmentSummaryDto(
    @SerialName("github_username") val githubUsername: String? = null,
    @SerialName("github_public_repos") val githubPublicRepos: Int = 0,
    @SerialName("github_total_stars") val githubTotalStars: Int = 0,
    @SerialName("github_top_languages") val githubTopLanguages: List<String> = emptyList(),
    @SerialName("github_highlights") val githubHighlights: List<String> = emptyList(),
    @SerialName("portfolio_summary") val portfolioSummary: String? = null,
    @SerialName("linkedin_verified") val linkedinVerified: Boolean = false,
    @SerialName("github_repos") val githubRepos: List<GitHubRepoSummaryDto>? = null,
    @SerialName("sources_fetched") val sourcesFetched: List<String> = emptyList(),
    @SerialName("source_statuses") val sourceStatuses: Map<String, String> = emptyMap(),
    @SerialName("fetch_warnings") val fetchWarnings: List<String> = emptyList(),
)

@Serializable
data class CandidateProfileDto(
    val id: String,
    @SerialName("user_id") val userId: String,
    @SerialName("full_name") val fullName: String? = null,
    val headline: String? = null,
    @SerialName("years_of_experience") val yearsOfExperience: Double = 0.0,
    @SerialName("cv_file_url") val cvFileUrl: String? = null,
    val skills: List<SkillItemDto> = emptyList(),
    val experiences: List<ExperienceItemDto> = emptyList(),
    @SerialName("external_links") val externalLinks: ExternalLinksDto = ExternalLinksDto(),
    @SerialName("enrichment_summary") val enrichmentSummary: EnrichmentSummaryDto = EnrichmentSummaryDto(),
    @SerialName("profile_summary") val profileSummary: String? = null,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("updated_at") val updatedAt: String? = null,
)

@Serializable
data class CandidateProfileUpdateRequestDto(
    @SerialName("full_name") val fullName: String? = null,
    val headline: String? = null,
    @SerialName("years_of_experience") val yearsOfExperience: Double? = null,
    val skills: List<SkillItemDto>? = null,
    val experiences: List<ExperienceItemDto>? = null,
    @SerialName("external_links") val externalLinks: ExternalLinksDto? = null,
    @SerialName("profile_summary") val profileSummary: String? = null,
)

fun SkillEvidenceItemDto.toDomain(): SkillEvidenceItem? {
    val label = sourceLabel?.trim().orEmpty()
    val excerpt = proofExcerpt?.trim().orEmpty()
    if (label.isEmpty() || excerpt.isEmpty()) return null
    return SkillEvidenceItem(
        sourceType = SkillEvidenceSourceType.fromWireValue(sourceType.orEmpty()),
        sourceLabel = label,
        sourceUrl = sourceUrl?.trim()?.takeIf { it.isNotEmpty() },
        proofExcerpt = excerpt,
    )
}

fun GitHubRepoSummaryDto.toDomain(): GitHubRepoSummary? {
    val repoName = name?.trim().orEmpty()
    if (repoName.isEmpty()) return null
    return GitHubRepoSummary(
        name = repoName,
        htmlUrl = htmlUrl?.trim()?.takeIf { it.isNotEmpty() },
        language = language?.trim()?.takeIf { it.isNotEmpty() },
        stars = stars.coerceAtLeast(0),
        topics = topics.orEmpty().mapNotNull { it.trim().takeIf(String::isNotEmpty) },
        description = description?.trim()?.takeIf { it.isNotEmpty() },
        readmeExcerpt = readmeExcerpt?.trim()?.takeIf { it.isNotEmpty() },
    )
}

fun SkillItemDto.toDomain(): SkillItem = SkillItem(
    name = name,
    category = SkillCategory.fromWireValue(category),
    level = SkillLevel.fromWireValue(level),
    verifiedBy = verifiedBy,
    levelRationale = levelRationale?.trim()?.takeIf { it.isNotEmpty() },
    evidenceItems = evidenceItems.orEmpty().mapNotNull { it.toDomain() },
)

fun ExperienceItemDto.toDomain(): ExperienceItem = ExperienceItem(
    title = title,
    organization = organization,
    itemType = ExperienceType.fromWireValue(itemType),
    duration = duration,
    description = description,
    technologies = technologies,
)

fun ExternalLinksDto.toDomain(): ExternalLinks = ExternalLinks(
    github = github,
    portfolio = portfolio,
    linkedin = linkedin,
    other = other,
)

fun EnrichmentSummaryDto.toDomain(): EnrichmentSummary = EnrichmentSummary(
    githubUsername = githubUsername,
    githubPublicRepos = githubPublicRepos,
    githubTotalStars = githubTotalStars,
    githubTopLanguages = githubTopLanguages,
    githubHighlights = githubHighlights,
    portfolioSummary = portfolioSummary,
    linkedinVerified = linkedinVerified,
    githubRepos = githubRepos.orEmpty().mapNotNull { it.toDomain() },
)

fun CandidateProfileDto.toDomain(): CandidateProfile = CandidateProfile(
    id = id,
    userId = userId,
    fullName = fullName,
    headline = headline,
    yearsOfExperience = yearsOfExperience,
    cvFileUrl = cvFileUrl,
    skills = skills.map { it.toDomain() },
    experiences = experiences.map { it.toDomain() },
    externalLinks = externalLinks.toDomain(),
    enrichmentSummary = enrichmentSummary.toDomain(),
    profileSummary = profileSummary,
    createdAt = createdAt,
    updatedAt = updatedAt,
)

fun SkillEvidenceItem.toDto(): SkillEvidenceItemDto = SkillEvidenceItemDto(
    sourceType = sourceType.wireValue,
    sourceLabel = sourceLabel,
    sourceUrl = sourceUrl,
    proofExcerpt = proofExcerpt,
)

fun SkillItem.toDto(): SkillItemDto = SkillItemDto(
    name = name,
    category = category.wireValue,
    level = level.wireValue,
    verifiedBy = verifiedBy,
    levelRationale = levelRationale,
    evidenceItems = evidenceItems.map { it.toDto() },
)

fun ExperienceItem.toDto(): ExperienceItemDto = ExperienceItemDto(
    title = title,
    organization = organization,
    itemType = itemType.wireValue,
    duration = duration,
    description = description,
    technologies = technologies,
)

fun ExternalLinks.toDto(): ExternalLinksDto = ExternalLinksDto(
    github = github,
    portfolio = portfolio,
    linkedin = linkedin,
    other = other,
)

fun CandidateProfileUpdate.toDto(): CandidateProfileUpdateRequestDto =
    CandidateProfileUpdateRequestDto(
        fullName = fullName,
        headline = headline,
        yearsOfExperience = yearsOfExperience,
        skills = skills?.map { it.toDto() },
        experiences = experiences?.map { it.toDto() },
        externalLinks = externalLinks?.toDto(),
        profileSummary = profileSummary,
    )
