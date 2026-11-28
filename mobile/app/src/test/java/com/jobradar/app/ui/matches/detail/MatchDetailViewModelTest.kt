package com.jobradar.app.ui.matches.detail

import androidx.lifecycle.SavedStateHandle
import com.jobradar.app.R
import com.jobradar.app.core.network.AppResult
import com.jobradar.app.core.network.NetworkErrorCodes
import com.jobradar.app.data.repository.MATCH_NOT_FOUND_CODE
import com.jobradar.app.domain.model.BulletSection
import com.jobradar.app.domain.model.CvTailorSuggestion
import com.jobradar.app.domain.model.GroundedBulletRewrite
import com.jobradar.app.domain.model.MatchResult
import com.jobradar.app.domain.model.ProjectUpgradeSuggestion
import com.jobradar.app.domain.model.ScoreBreakdown
import com.jobradar.app.domain.model.TailorEvidenceSource
import com.jobradar.app.domain.model.WebEvidence
import com.jobradar.app.fake.FakeMatchRepository
import com.jobradar.app.util.MainDispatcherRule
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class MatchDetailViewModelTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private lateinit var matchRepository: FakeMatchRepository

    @Before
    fun setUp() {
        matchRepository = FakeMatchRepository()
    }

    @Test
    fun `loadDetail reads MatchDetailRoute arguments and exposes Loaded state`() =
        runTest(mainDispatcherRule.testDispatcher) {
            val expected = sampleMatch(id = "match-7", jobId = "job-11")
            matchRepository.matchDetailProvider = { jobId, matchId ->
                assertEquals("job-11", jobId)
                assertEquals("match-7", matchId)
                AppResult.Success(expected)
            }
            val viewModel = createViewModel()

            viewModel.loadDetail()
            advanceUntilIdle()

            val loaded = viewModel.uiState.value as MatchDetailUiState.Loaded
            assertEquals(expected, loaded.match)
            assertEquals(expected.matchScore, loaded.projectedScore)
            assertTrue(loaded.tailorState is CvTailorUiState.Idle)
        }

    @Test
    fun `unknown matchId sets Error state with matches_error_not_found`() =
        runTest(mainDispatcherRule.testDispatcher) {
            matchRepository.matchDetailProvider = { _, _ ->
                AppResult.Error(code = MATCH_NOT_FOUND_CODE, message = "Not found")
            }
            val viewModel = createViewModel(matchId = "missing")

            viewModel.loadDetail()
            advanceUntilIdle()

            assertTrue(viewModel.uiState.value is MatchDetailUiState.Error)
            assertEquals(
                R.string.matches_error_not_found,
                (viewModel.uiState.value as MatchDetailUiState.Error).messageRes,
            )
        }

    @Test
    fun `toggleSimulatedSkill and clearSimulatedSkills update projected score immediately`() =
        runTest(mainDispatcherRule.testDispatcher) {
            val match = sampleMatch(
                id = "match-7",
                jobId = "job-11",
                matchScore = 72,
                skillsScore = 60,
                missingSkills = listOf("Ktor", "GraphQL"),
            )
            matchRepository.matchDetailProvider = { _, _ -> AppResult.Success(match) }
            val viewModel = createViewModel()

            viewModel.loadDetail()
            advanceUntilIdle()

            viewModel.toggleSimulatedSkill("Ktor")
            val afterOne = viewModel.uiState.value as MatchDetailUiState.Loaded
            assertEquals(setOf("Ktor"), afterOne.simulatedLearnedSkills)
            assertEquals(80, afterOne.whatIfProjection.projectedSkillsScore)
            assertEquals(82, afterOne.projectedScore)

            viewModel.toggleSimulatedSkill("Ktor")
            val toggledOff = viewModel.uiState.value as MatchDetailUiState.Loaded
            assertTrue(toggledOff.simulatedLearnedSkills.isEmpty())
            assertEquals(72, toggledOff.projectedScore)

            viewModel.toggleSimulatedSkill("GraphQL")
            viewModel.clearSimulatedSkills()
            val cleared = viewModel.uiState.value as MatchDetailUiState.Loaded
            assertTrue(cleared.simulatedLearnedSkills.isEmpty())
            assertEquals(72, cleared.projectedScore)
        }

    @Test
    fun `requestCvTailoring populates Success state and maps network errors cleanly`() =
        runTest(mainDispatcherRule.testDispatcher) {
            val match = sampleMatch(id = "match-7", jobId = "job-11")
            matchRepository.matchDetailProvider = { _, _ -> AppResult.Success(match) }
            val suggestion = CvTailorSuggestion(
                matchId = "match-7",
                companyName = "MoMo",
                jobTitle = "Android Developer",
                rewrittenBullets = listOf(
                    GroundedBulletRewrite(
                        section = BulletSection.PROJECT,
                        originalText = "Built FoodieNow in Kotlin",
                        rewrittenText = "Phát triển ứng dụng FoodieNow với Kotlin và Jetpack Compose.",
                        highlightedKeywords = listOf("Kotlin", "Jetpack Compose"),
                        evidenceSource = TailorEvidenceSource.GITHUB_REPO,
                        evidenceRef = "github:FoodieNow",
                        evidenceExcerpt = "Built FoodieNow in Kotlin with Jetpack Compose",
                        groundingVerified = true,
                    ),
                ),
                projectRecommendations = listOf(
                    ProjectUpgradeSuggestion(
                        title = "Bổ sung Ktor Client",
                        targetSkills = listOf("Ktor"),
                        description = "Tích hợp Ktor Client thay thế HTTP tĩnh.",
                        referenceRepo = "github:FoodieNow",
                        estimatedEffort = "2 ngày",
                    ),
                ),
            )
            matchRepository.tailorCvProvider = { matchId, forceRefresh ->
                assertEquals("match-7", matchId)
                if (forceRefresh) {
                    AppResult.Error(code = NetworkErrorCodes.NETWORK_ERROR, message = "Offline")
                } else {
                    AppResult.Success(suggestion)
                }
            }

            val viewModel = createViewModel()
            viewModel.loadDetail()
            advanceUntilIdle()

            viewModel.requestCvTailoring()
            advanceUntilIdle()

            val successLoaded = viewModel.uiState.value as MatchDetailUiState.Loaded
            assertEquals(1, matchRepository.tailorCvCalls)
            assertEquals(CvTailorUiState.Success(suggestion), successLoaded.tailorState)

            viewModel.requestCvTailoring(forceRefresh = true)
            advanceUntilIdle()

            val errorLoaded = viewModel.uiState.value as MatchDetailUiState.Loaded
            assertTrue(errorLoaded.tailorState is CvTailorUiState.Error)
            val errState = errorLoaded.tailorState as CvTailorUiState.Error
            assertEquals(R.string.auth_error_network, errState.messageRes)
            assertEquals("Offline", errState.detailMessage)
        }

    private fun createViewModel(
        jobId: String = "job-11",
        matchId: String = "match-7",
    ) = MatchDetailViewModel(
        savedStateHandle = SavedStateHandle(mapOf("jobId" to jobId, "matchId" to matchId)),
        matchRepository = matchRepository,
    )

    private fun sampleMatch(
        id: String,
        jobId: String,
        matchScore: Int = 88,
        skillsScore: Int = 92,
        missingSkills: List<String> = listOf("Ktor"),
    ) = MatchResult(
        id = id,
        jobId = jobId,
        profileId = "prof-1",
        companyId = "comp-1",
        jobPostingId = "jp-1",
        companyName = "MoMo",
        companyWebsite = "https://momo.vn",
        companyLocation = "HCMC",
        companyIndustry = "Fintech",
        companySizeRange = "1000+",
        jobTitle = "Android Developer",
        jobLevel = "fresher",
        jobSourceUrl = null,
        matchScore = matchScore,
        scoreBreakdown = ScoreBreakdown(skills = skillsScore, experience = 80, projects = 88),
        matchedSkills = listOf("Kotlin", "Jetpack Compose"),
        missingSkills = missingSkills,
        reasoning = "Great match",
        webEvidence = listOf(WebEvidence("Tech Blog", "https://momo.vn/tech", "Kotlin stack")),
        createdAt = null,
    )
}
