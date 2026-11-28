package com.jobradar.app.domain.model

enum class BulletSection {
    EXPERIENCE,
    PROJECT,
    SUMMARY,
}

enum class TailorEvidenceSource {
    CV,
    GITHUB_REPO,
}

data class GroundedBulletRewrite(
    val section: BulletSection,
    val originalText: String,
    val rewrittenText: String,
    val highlightedKeywords: List<String>,
    val evidenceSource: TailorEvidenceSource,
    val evidenceRef: String,
    val evidenceExcerpt: String,
    val groundingVerified: Boolean,
)

data class ProjectUpgradeSuggestion(
    val title: String,
    val targetSkills: List<String>,
    val description: String,
    val referenceRepo: String?,
    val estimatedEffort: String?,
)

data class CvTailorSuggestion(
    val matchId: String,
    val companyName: String,
    val jobTitle: String,
    val rewrittenBullets: List<GroundedBulletRewrite>,
    val projectRecommendations: List<ProjectUpgradeSuggestion>,
)
