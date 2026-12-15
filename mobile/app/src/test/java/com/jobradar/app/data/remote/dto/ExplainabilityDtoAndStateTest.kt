package com.jobradar.app.data.remote.dto

import androidx.lifecycle.SavedStateHandle
import com.jobradar.app.core.network.AppResult
import com.jobradar.app.domain.model.CandidateSourceType
import com.jobradar.app.domain.model.CompanySourceType
import com.jobradar.app.domain.model.MatchExplanationDetails
import com.jobradar.app.domain.model.MatchResult
import com.jobradar.app.domain.model.PillarExplanation
import com.jobradar.app.domain.model.PillarExplanations
import com.jobradar.app.domain.model.ScoreBreakdown
import com.jobradar.app.domain.model.SkillAssessment
import com.jobradar.app.domain.model.SkillEvidenceSourceType
import com.jobradar.app.domain.model.SkillMatchStatus
import com.jobradar.app.domain.model.TailorJdSourceType
import com.jobradar.app.fake.FakeMatchRepository
import com.jobradar.app.ui.matches.detail.MatchDetailUiState
import com.jobradar.app.ui.matches.detail.MatchDetailViewModel
import com.jobradar.app.util.MainDispatcherRule
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ExplainabilityDtoAndStateTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private val json = Json {
        ignoreUnknownKeys = true
        explicitNulls = false
    }

    @Test
    fun `profile DTO parses v1_2 provenance and legacy v1_0 without errors`() {
        val v12Json = """
            {
              "id": "p-1",
              "user_id": "u-1",
              "skills": [
                {
                  "name": "Kotlin",
                  "category": "language",
                  "level": "advanced",
                  "verified_by": ["cv", "github"],
                  "level_rationale": "Triển khai 2 repo Android hoàn chỉnh bằng Kotlin.",
                  "evidence_items": [
                    {
                      "source_type": "github_repo",
                      "source_label": "GitHub: FoodieNow",
                      "source_url": "https://github.com/dev/FoodieNow",
                      "proof_excerpt": "Ngôn ngữ chính Kotlin (12★)"
                    },
                    {
                      "source_type": "cv",
                      "source_label": "CV: Đồ án tốt nghiệp",
                      "source_url": "javascript:alert(1)",
                      "proof_excerpt": "Xây dựng module Kotlin Coroutines"
                    }
                  ]
                }
              ],
              "enrichment_summary": {
                "github_username": "dev",
                "github_repos": [
                  { "name": "FoodieNow", "html_url": "https://github.com/dev/FoodieNow", "language": "Kotlin", "stars": 12 }
                ]
              }
            }
        """.trimIndent()
        val parsed = json.decodeFromString<CandidateProfileDto>(v12Json).toDomain()
        val kotlin = parsed.skills.first()
        assertTrue(kotlin.hasProvenanceDetails)
        assertEquals("Triển khai 2 repo Android hoàn chỉnh bằng Kotlin.", kotlin.levelRationale)
        assertEquals(2, kotlin.evidenceItems.size)
        assertEquals(SkillEvidenceSourceType.GITHUB, kotlin.evidenceItems[0].sourceType)
        assertTrue(kotlin.evidenceItems[0].hasSafeSourceUrl)
        assertFalse(kotlin.evidenceItems[1].hasSafeSourceUrl)
        assertEquals("FoodieNow", parsed.enrichmentSummary.githubRepos.first().name)
        assertEquals(2, kotlin.toDto().evidenceItems?.size)

        val legacyJson = """
            {"id":"p-0","user_id":"u-1","skills":[{"name":"SQL","level_rationale":null,"evidence_items":null}],"enrichment_summary":{"github_repos":null}}
        """.trimIndent()
        val legacy = json.decodeFromString<CandidateProfileDto>(legacyJson).toDomain()
        assertFalse(legacy.skills.first().hasProvenanceDetails)
        assertTrue(legacy.enrichmentSummary.githubRepos.isEmpty())
    }

    @Test
    fun `match DTO parses v1_2 explanation_details and legacy v1_0 safely`() {
        val v12Json = """
            {
              "id": "m-1", "job_id": "j-1", "profile_id": "p-1", "company_id": "c-1",
              "match_score": 88,
              "score_breakdown": {"skills": 90, "experience": 82, "projects": 88},
              "matched_skills": ["Kotlin"], "missing_skills": ["Ktor"],
              "explanation_details": {
                "pillar_explanations": {
                  "skills": {"score": 90, "positive_factors": "Khớp Kotlin/Compose", "limiting_factors": "Thiếu Ktor", "source_tags": ["GitHub: FoodieNow"]},
                  "experience": {"score": 82, "positive_factors": "Có đồ án thực tế", "limiting_factors": null, "source_tags": []},
                  "projects": {"score": 88, "positive_factors": "Clean Architecture", "source_tags": ["CV"]}
                },
                "skill_assessments": [
                  {
                    "skill_name": "Kotlin", "status": "matched",
                    "candidate_source_type": "github", "candidate_source_label": "GitHub: FoodieNow",
                    "candidate_source_url": "https://github.com/dev/FoodieNow", "candidate_proof": "Clean Architecture Kotlin",
                    "company_source_type": "jd_required", "company_source_label": "JD: Bắt buộc",
                    "company_source_url": "https://momo.vn/careers", "company_requirement_proof": "Yêu cầu Kotlin 1+ năm",
                    "fit_rationale": "Đáp ứng trực tiếp yêu cầu ngôn ngữ chính.", "grounding_verified": true
                  },
                  {
                    "skill_name": "Ktor", "status": "missing",
                    "candidate_source_type": "none", "candidate_source_label": "", "candidate_proof": "",
                    "company_source_type": "jd_nice_to_have", "company_source_label": "JD: Ưu tiên",
                    "company_requirement_proof": "Ưu tiên biết Ktor Client", "fit_rationale": "Chưa có bằng chứng Ktor.",
                    "grounding_verified": true
                  }
                ],
                "key_claims": [{"claim": "Nền tảng Kotlin vững", "candidate_cite": "GitHub: FoodieNow", "company_cite": "JD: Bắt buộc"}]
              }
            }
        """.trimIndent()
        val match = json.decodeFromString<MatchResultDto>(v12Json).toDomain()
        val details = match.explanationDetails
        assertTrue(details.pillarExplanations?.hasAnyContent == true)
        assertEquals("Khớp Kotlin/Compose", details.pillarExplanations?.skills?.positiveFactors)
        assertEquals(2, details.skillAssessments.size)
        assertEquals("Kotlin", details.primarySkillAssessment?.skillName)
        assertEquals(CandidateSourceType.GITHUB, details.primarySkillAssessment?.candidateSourceType)
        assertTrue(details.primarySkillAssessment?.hasSafeCandidateUrl == true)
        assertEquals(CompanySourceType.JD_NICE_TO_HAVE, details.firstMissingAssessment?.companySourceType)
        assertEquals(1, details.keyClaims.size)

        val legacyNoDetails = json.decodeFromString<MatchResultDto>(
            """{"id":"m-0","job_id":"j-1","profile_id":"p-1","company_id":"c-1","match_score":70}"""
        ).toDomain()
        assertTrue(legacyNoDetails.explanationDetails.skillAssessments.isEmpty())

        val legacyNullDetails = json.decodeFromString<MatchResultDto>(
            """{"id":"m-2","job_id":"j-1","profile_id":"p-1","company_id":"c-1","explanation_details":null}"""
        ).toDomain()
        assertNull(legacyNullDetails.explanationDetails.pillarExplanations)
    }

    @Test
    fun `tailor CV DTO parses v1_2 JD alignment fields and legacy v1_0 safely`() {
        val v12Json = """
            {
              "match_id": "m-1", "company_name": "MoMo", "job_title": "Android Engineer",
              "rewritten_bullets": [
                {
                  "section": "project", "original_text": "Built app", "rewritten_text": "Phát triển app Kotlin",
                  "highlighted_keywords": ["Kotlin"], "evidence_source": "github_repo",
                  "evidence_ref": "FoodieNow", "evidence_excerpt": "Built FoodieNow with Kotlin",
                  "grounding_verified": true, "jd_source_type": "company_tech_stack",
                  "jd_requirement_target": "Clean Architecture & Coroutines",
                  "improvement_rationale": "Bổ sung ngữ cảnh kiến trúc khớp stack MoMo."
                }
              ],
              "project_recommendations": [
                {
                  "title": "Thêm Ktor", "target_skills": ["Ktor"], "description": "Tích hợp Ktor",
                  "company_gap_rationale": "JD MoMo ưu tiên Ktor Client cho tầng mạng."
                }
              ]
            }
        """.trimIndent()
        val parsed = json.decodeFromString<TailorCvResponseDto>(v12Json).toDomain()
        val bullet = parsed.rewrittenBullets.first()
        assertEquals(TailorJdSourceType.COMPANY_TECH_STACK, bullet.jdSourceType)
        assertTrue(bullet.hasJdAlignmentDetails)
        assertEquals("JD MoMo ưu tiên Ktor Client cho tầng mạng.", parsed.projectRecommendations.first().companyGapRationale)

        val legacyJson = """
            {"match_id":"m-0","rewritten_bullets":[{"original_text":"A","rewritten_text":"B","evidence_ref":"CV","evidence_excerpt":"Built A","grounding_verified":true,"jd_requirement_target":null}],"project_recommendations":[{"title":"P","description":"D","company_gap_rationale":null}]}
        """.trimIndent()
        val legacy = json.decodeFromString<TailorCvResponseDto>(legacyJson).toDomain()
        assertFalse(legacy.rewrittenBullets.first().hasJdAlignmentDetails)
        assertEquals("", legacy.projectRecommendations.first().companyGapRationale)
    }

    @Test
    fun `inspecting skill evidence is independent of What-If simulation state`() =
        runTest(mainDispatcherRule.testDispatcher) {
            val repo = FakeMatchRepository()
            val match = MatchResult(
                id = "m-1", jobId = "j-1", profileId = "p-1", companyId = "c-1",
                jobPostingId = "jp-1", companyName = "MoMo", companyWebsite = null,
                companyLocation = null, companyIndustry = null, companySizeRange = null,
                jobTitle = "Android Engineer", jobLevel = "fresher", jobSourceUrl = null,
                matchScore = 72, scoreBreakdown = ScoreBreakdown(skills = 60, experience = 80, projects = 88),
                matchedSkills = listOf("Kotlin"), missingSkills = listOf("Ktor", "GraphQL"),
                reasoning = "Good", webEvidence = emptyList(), createdAt = null,
                explanationDetails = MatchExplanationDetails(
                    pillarExplanations = PillarExplanations(skills = PillarExplanation(60, "Có Kotlin")),
                    skillAssessments = listOf(
                        SkillAssessment("Kotlin", SkillMatchStatus.MATCHED, CandidateSourceType.GITHUB, "GitHub: FoodieNow"),
                        SkillAssessment("Ktor", SkillMatchStatus.MISSING, CandidateSourceType.NONE, ""),
                    ),
                ),
            )
            repo.matchDetailProvider = { _, _ -> AppResult.Success(match) }
            val vm = MatchDetailViewModel(SavedStateHandle(mapOf("jobId" to "j-1", "matchId" to "m-1")), repo)
            vm.loadDetail()
            advanceUntilIdle()

            vm.toggleSimulatedSkill("Ktor")
            vm.inspectSkillEvidence("kotlin")
            val inspecting = vm.uiState.value as MatchDetailUiState.Loaded
            assertEquals(setOf("Ktor"), inspecting.simulatedLearnedSkills)
            assertEquals(82, inspecting.projectedScore)
            assertEquals("Kotlin", inspecting.inspectedSkillAssessment?.skillName)

            vm.toggleSimulatedSkill("GraphQL")
            val bothActive = vm.uiState.value as MatchDetailUiState.Loaded
            assertEquals(setOf("Ktor", "GraphQL"), bothActive.simulatedLearnedSkills)
            assertEquals("Kotlin", bothActive.inspectedSkillAssessment?.skillName)

            vm.dismissSkillEvidence()
            val afterDismiss = vm.uiState.value as MatchDetailUiState.Loaded
            assertNull(afterDismiss.inspectedSkillAssessment)
            assertEquals(setOf("Ktor", "GraphQL"), afterDismiss.simulatedLearnedSkills)

            vm.inspectSkillEvidence("Ktor")
            vm.clearSimulatedSkills()
            val afterClearSim = vm.uiState.value as MatchDetailUiState.Loaded
            assertTrue(afterClearSim.simulatedLearnedSkills.isEmpty())
            assertEquals("Ktor", afterClearSim.inspectedSkillAssessment?.skillName)
        }

    @Test
    fun `match DTO moves matched skill without candidate proof to missingSkills`() {
        val rawJson = """
            {
              "id": "m-stale", "job_id": "j-1", "profile_id": "p-1", "company_id": "c-1",
              "match_score": 76, "matched_skills": ["Kotlin", "MVVM"], "missing_skills": ["Ktor"],
              "explanation_details": {
                "skill_assessments": [
                  {
                    "skill_name": "Kotlin", "status": "matched",
                    "candidate_source_type": "github", "candidate_source_label": "GitHub: Skill-Exchange",
                    "candidate_proof": "Kotlin repo", "company_source_label": "JD: Yêu cầu bắt buộc",
                    "fit_rationale": "Khớp Kotlin."
                  },
                  {
                    "skill_name": "MVVM", "status": "matched",
                    "candidate_source_type": "none", "candidate_source_label": "Chưa có bằng chứng trong Hồ sơ/GitHub",
                    "candidate_proof": "Chưa ghi nhận bằng chứng triển khai MVVM trong CV hoặc GitHub công khai.",
                    "company_source_label": "JD: Yêu cầu bắt buộc",
                    "fit_rationale": "Ứng viên đã thực hành MVVM tại Chưa có bằng chứng trong Hồ sơ/GitHub."
                  }
                ]
              }
            }
        """.trimIndent()
        val domain = json.decodeFromString<MatchResultDto>(rawJson).toDomain()
        assertEquals(listOf("Kotlin"), domain.matchedSkills)
        assertEquals(listOf("Ktor", "MVVM"), domain.missingSkills)
        val mvvm = domain.findSkillAssessment("MVVM")!!
        assertEquals(SkillMatchStatus.MISSING, mvvm.status)
        assertFalse(mvvm.fitRationale.contains("Ứng viên đã thực hành MVVM tại Chưa có"))
    }
}
