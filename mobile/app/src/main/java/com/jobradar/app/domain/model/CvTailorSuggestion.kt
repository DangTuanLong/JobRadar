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

enum class TailorJdSourceType(val wireValue: String) {
    JD_REQUIRED("jd_required"),
    JD_NICE_TO_HAVE("jd_nice_to_have"),
    JD_DESCRIPTION("jd_description"),
    COMPANY_TECH_STACK("company_tech_stack"),
    ;

    companion object {
        fun fromWireValue(raw: String): TailorJdSourceType {
            val normalized = raw.trim().lowercase()
            return entries.firstOrNull { it.wireValue == normalized } ?: JD_REQUIRED
        }
    }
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
    val jdSourceType: TailorJdSourceType = TailorJdSourceType.JD_REQUIRED,
    val jdRequirementTarget: String = "",
    val improvementRationale: String = "",
) {
    val hasJdAlignmentDetails: Boolean
        get() = jdRequirementTarget.isNotBlank() || improvementRationale.isNotBlank()
}

data class ProjectUpgradeSuggestion(
    val title: String,
    val targetSkills: List<String>,
    val description: String,
    val referenceRepo: String?,
    val estimatedEffort: String?,
    val companyGapRationale: String = "",
)

data class CvTailorSuggestion(
    val matchId: String,
    val companyName: String,
    val jobTitle: String,
    val rewrittenBullets: List<GroundedBulletRewrite>,
    val projectRecommendations: List<ProjectUpgradeSuggestion>,
)
