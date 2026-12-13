package com.jobradar.app.domain.model

import java.util.Locale

enum class CandidateSourceType(val wireValue: String) {
    CV("cv"),
    GITHUB("github"),
    PORTFOLIO("portfolio"),
    LINKEDIN_PDF("linkedin_pdf"),
    NONE("none"),
    ;

    companion object {
        fun fromWireValue(raw: String): CandidateSourceType = when (raw.trim().lowercase(Locale.ROOT)) {
            "cv" -> CV
            "github", "github_repo" -> GITHUB
            "portfolio" -> PORTFOLIO
            "linkedin_pdf", "linkedin" -> LINKEDIN_PDF
            else -> NONE
        }
    }
}

enum class CompanySourceType(val wireValue: String) {
    JD_REQUIRED("jd_required"),
    JD_NICE_TO_HAVE("jd_nice_to_have"),
    JD_DESCRIPTION("jd_description"),
    COMPANY_TECH_STACK("company_tech_stack"),
    WEB_EVIDENCE("web_evidence"),
    ;

    companion object {
        fun fromWireValue(raw: String): CompanySourceType {
            val normalized = raw.trim().lowercase(Locale.ROOT)
            return entries.firstOrNull { it.wireValue == normalized } ?: JD_REQUIRED
        }
    }
}

enum class SkillMatchStatus(val wireValue: String) {
    MATCHED("matched"),
    MISSING("missing"),
    ;

    companion object {
        fun fromWireValue(raw: String): SkillMatchStatus =
            if (raw.trim().lowercase(Locale.ROOT) == "missing") MISSING else MATCHED
    }
}

data class PillarExplanation(
    val score: Int = 0,
    val positiveFactors: String = "",
    val limitingFactors: String? = null,
    val sourceTags: List<String> = emptyList(),
) {
    val hasContent: Boolean
        get() = positiveFactors.isNotBlank() || !limitingFactors.isNullOrBlank() || sourceTags.isNotEmpty()
}

data class PillarExplanations(
    val skills: PillarExplanation = PillarExplanation(),
    val experience: PillarExplanation = PillarExplanation(),
    val projects: PillarExplanation = PillarExplanation(),
) {
    val hasAnyContent: Boolean
        get() = skills.hasContent || experience.hasContent || projects.hasContent
}

data class SkillAssessment(
    val skillName: String,
    val status: SkillMatchStatus = SkillMatchStatus.MATCHED,
    val candidateSourceType: CandidateSourceType = CandidateSourceType.NONE,
    val candidateSourceLabel: String = "",
    val candidateSourceUrl: String? = null,
    val candidateProof: String = "",
    val companySourceType: CompanySourceType = CompanySourceType.JD_REQUIRED,
    val companySourceLabel: String = "",
    val companySourceUrl: String? = null,
    val companyRequirementProof: String = "",
    val fitRationale: String = "",
    val groundingVerified: Boolean = false,
) {
    val hasSafeCandidateUrl: Boolean
        get() = isSafeWebUrl(candidateSourceUrl)

    val hasSafeCompanyUrl: Boolean
        get() = isSafeWebUrl(companySourceUrl)
}

data class KeyClaim(
    val claim: String,
    val candidateCite: String = "",
    val companyCite: String = "",
)

data class MatchExplanationDetails(
    val pillarExplanations: PillarExplanations? = null,
    val skillAssessments: List<SkillAssessment> = emptyList(),
    val keyClaims: List<KeyClaim> = emptyList(),
) {
    fun findAssessment(skillName: String): SkillAssessment? {
        val target = skillName.trim().lowercase(Locale.ROOT)
        if (target.isEmpty()) return null
        return skillAssessments.firstOrNull { it.skillName.trim().lowercase(Locale.ROOT) == target }
    }

    val primarySkillAssessment: SkillAssessment?
        get() = skillAssessments.firstOrNull { it.status == SkillMatchStatus.MATCHED }
            ?: skillAssessments.firstOrNull()

    val firstMissingAssessment: SkillAssessment?
        get() = skillAssessments.firstOrNull { it.status == SkillMatchStatus.MISSING }
}
