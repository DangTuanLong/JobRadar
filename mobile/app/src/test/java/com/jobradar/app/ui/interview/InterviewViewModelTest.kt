package com.jobradar.app.ui.interview

import androidx.lifecycle.SavedStateHandle
import com.jobradar.app.R
import com.jobradar.app.core.network.AppResult
import com.jobradar.app.domain.model.CitedFeedbackItem
import com.jobradar.app.domain.model.InterviewInputMode
import com.jobradar.app.domain.model.InterviewSession
import com.jobradar.app.domain.model.InterviewSessionStatus
import com.jobradar.app.domain.model.InterviewStreamEvent
import com.jobradar.app.domain.model.InterviewTurn
import com.jobradar.app.domain.model.InterviewTurnRole
import com.jobradar.app.domain.model.PillarEvaluationDetail
import com.jobradar.app.domain.model.RubricBreakdown
import com.jobradar.app.domain.model.RubricPillarRationales
import com.jobradar.app.domain.model.SummaryFeedback
import com.jobradar.app.domain.model.TurnFeedback
import com.jobradar.app.domain.model.TurnScoreHint
import com.jobradar.app.domain.repository.InterviewRepository
import com.jobradar.app.util.MainDispatcherRule
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class InterviewViewModelTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private class FakeInterviewRepository : InterviewRepository {
        var createResult: AppResult<InterviewSession> = AppResult.Success(sampleSession())
        var streamFactory: (String, String, InterviewInputMode) -> Flow<InterviewStreamEvent> = { _, _, _ ->
            flow {}
        }
        var lastInputMode: InterviewInputMode? = null
        var lastForceNew: Boolean? = null
        var streamCancelledCount = 0

        override suspend fun createSession(
            matchId: String?,
            jobPostingId: String?,
            totalTurns: Int,
            forceNew: Boolean,
        ): AppResult<InterviewSession> {
            lastForceNew = forceNew
            return createResult
        }

        override suspend fun getSession(sessionId: String): AppResult<InterviewSession> = createResult

        override fun streamTurn(
            sessionId: String,
            answerText: String,
            inputMode: InterviewInputMode,
        ): Flow<InterviewStreamEvent> {
            lastInputMode = inputMode
            return streamFactory(sessionId, answerText, inputMode)
        }
    }

    @Test
    fun startAndStreamIntermediateAndFinalTurn_accumulatesTokensAndShowsRubric() = runTest {
        val repo = FakeInterviewRepository()
        val liveStream = MutableSharedFlow<InterviewStreamEvent>()
        repo.streamFactory = { _, _, _ -> liveStream }

        val viewModel = InterviewViewModel(
            savedStateHandle = SavedStateHandle(
                mapOf(
                    "matchId" to "match-1",
                    "companyName" to "MoMo",
                    "jobTitle" to "Fresher Android",
                ),
            ),
            interviewRepository = repo,
        )

        viewModel.startSession()
        advanceUntilIdle()
        assertEquals(InterviewPhase.Active, viewModel.uiState.value.phase)
        assertEquals(1, viewModel.uiState.value.messages.size)

        // Voice transcript populates editable draft, then user fixes IT English term before sending
        viewModel.onVoiceListeningStarted()
        viewModel.onVoiceTranscript("Tôi dùng Cốt lin Coroutines", isFinal = true)
        viewModel.onDraftAnswerChanged("Tôi dùng Kotlin Coroutines và StateFlow.")
        viewModel.submitAnswer()
        advanceUntilIdle()

        assertEquals(InterviewInputMode.VOICE, repo.lastInputMode)
        assertTrue(viewModel.uiState.value.isStreamingReply)
        assertEquals(3, viewModel.uiState.value.messages.size)

        liveStream.emit(InterviewStreamEvent.Token("Rất tốt! "))
        advanceUntilIdle()
        assertEquals("Rất tốt! ", viewModel.uiState.value.messages.last().content)

        liveStream.emit(InterviewStreamEvent.Token("Bạn dùng Hilt thế nào?"))
        advanceUntilIdle()
        assertEquals("Rất tốt! Bạn dùng Hilt thế nào?", viewModel.uiState.value.messages.last().content)

        liveStream.emit(
            InterviewStreamEvent.TurnComplete(
                turnNumber = 2,
                nextQuestion = "Rất tốt! Bạn dùng Hilt thế nào?",
                targetSkill = "Hilt",
                turnFeedback = TurnFeedback(
                    scoreHint = TurnScoreHint.GOOD,
                    keyTakeaway = "Nắm vững viewModelScope",
                    demonstratedProof = "Dùng viewModelScope và StateFlow",
                    referenceAnchor = "GitHub: JobRadar",
                ),
                isFinalTurn = false,
            ),
        )
        liveStream.emit(InterviewStreamEvent.Done(InterviewSessionStatus.IN_PROGRESS))
        advanceUntilIdle()

        val afterTurn1 = viewModel.uiState.value
        assertFalse(afterTurn1.isStreamingReply)
        assertEquals(2, afterTurn1.currentTurn)
        assertEquals("Hilt", afterTurn1.messages.last().targetSkill)
        assertEquals(TurnScoreHint.GOOD, afterTurn1.messages[1].turnFeedback?.scoreHint)
        assertTrue(afterTurn1.messages[1].turnFeedback?.hasDetailedFeedback == true)

        // Final turn emits Evaluation + Done -> Completed with Rubric
        val finalStream = MutableSharedFlow<InterviewStreamEvent>()
        repo.streamFactory = { _, _, _ -> finalStream }
        viewModel.onDraftAnswerChanged("Tôi dùng @HiltViewModel và SingletonComponent.")
        viewModel.submitAnswer()
        advanceUntilIdle()

        finalStream.emit(InterviewStreamEvent.Token("Cảm ơn bạn đã hoàn thành!"))
        finalStream.emit(
            InterviewStreamEvent.TurnComplete(
                turnNumber = 2,
                nextQuestion = "Cảm ơn bạn đã hoàn thành!",
                targetSkill = "Hilt",
                turnFeedback = TurnFeedback(TurnScoreHint.GOOD, "Chính xác"),
                isFinalTurn = true,
            ),
        )
        finalStream.emit(
            InterviewStreamEvent.Evaluation(
                overallScore = 86,
                rubricBreakdown = RubricBreakdown(fundamentals = 85, projectDepth = 88, communication = 84),
                summaryFeedback = SummaryFeedback(
                    strengths = listOf("[Lượt #1] Chắc Kotlin"),
                    improvements = listOf("[Lượt #2] Đào sâu Testing"),
                    recommendedTopics = listOf("Turbine Flow Test"),
                    pillarRationales = RubricPillarRationales(
                        fundamentals = PillarEvaluationDetail(85, "[Lượt #1] Rõ Coroutines", listOf(1)),
                    ),
                    citedStrengths = listOf(CitedFeedbackItem("Làm chủ StateFlow", listOf(1))),
                ),
            ),
        )
        finalStream.emit(InterviewStreamEvent.Done(InterviewSessionStatus.COMPLETED))
        advanceUntilIdle()

        val completed = viewModel.uiState.value
        assertEquals(InterviewPhase.Completed, completed.phase)
        assertEquals(86, completed.overallScore)
        assertEquals(88, completed.rubricBreakdown?.projectDepth)
        assertEquals(listOf(1), completed.summaryFeedback?.pillarRationales?.fundamentals?.citedTurns)
        assertEquals(1, completed.summaryFeedback?.citedStrengths?.size)
    }

    @Test
    fun streamError_restoresDraftAndCancelActiveStream_cancelsFlowCleanly() = runTest {
        val repo = FakeInterviewRepository()
        repo.streamFactory = { _, _, _ ->
            flow {
                emit(InterviewStreamEvent.Error("INTERVIEW_STREAM_FAILED", "Upstream dropped"))
            }
        }
        val viewModel = InterviewViewModel(
            savedStateHandle = SavedStateHandle(mapOf("matchId" to "match-2")),
            interviewRepository = repo,
        )
        viewModel.startSession()
        advanceUntilIdle()

        viewModel.onDraftAnswerChanged("Câu trả lời quan trọng cần giữ lại.")
        viewModel.submitAnswer()
        advanceUntilIdle()

        assertEquals("Câu trả lời quan trọng cần giữ lại.", viewModel.uiState.value.draftAnswer)
        assertEquals(R.string.interview_error_stream, viewModel.uiState.value.streamErrorRes)
        assertFalse(viewModel.uiState.value.isStreamingReply)

        // Verify cancelling active stream cancels the underlying Flow collector cleanly
        repo.streamFactory = { _, _, _ ->
            flow {
                try {
                    emit(InterviewStreamEvent.Token("Đang gõ..."))
                    awaitCancellation()
                } finally {
                    repo.streamCancelledCount++
                }
            }
        }
        viewModel.submitAnswer()
        advanceUntilIdle()
        assertTrue(viewModel.uiState.value.isStreamingReply)

        viewModel.cancelActiveStream()
        advanceUntilIdle()
        assertFalse(viewModel.uiState.value.isStreamingReply)
        assertEquals(1, repo.streamCancelledCount)
    }

    @Test
    fun startSession_resumesMultiTurnSession_andForceRestartAbandonsOldDraft() = runTest {
        val resumedSession = sampleSession().copy(
            id = "sess-resumed",
            currentTurn = 2,
            turns = listOf(
                InterviewTurn(
                    "t1-ai", "sess-resumed", 1, InterviewTurnRole.INTERVIEWER, "Câu 1 về Room?", "Room", null, null,
                ),
                InterviewTurn(
                    "t1-user",
                    "sess-resumed",
                    1,
                    InterviewTurnRole.CANDIDATE,
                    "Em dùng Room với Flow.",
                    "Room",
                    TurnFeedback(TurnScoreHint.GOOD, "Đúng trọng tâm"),
                    null,
                ),
                InterviewTurn(
                    "t2-ai", "sess-resumed", 2, InterviewTurnRole.INTERVIEWER, "Câu 2 về Hilt?", "Hilt", null, null,
                ),
            ),
        )
        val repo = FakeInterviewRepository().apply {
            createResult = AppResult.Success(resumedSession)
        }
        val savedState = SavedStateHandle(
            mapOf("matchId" to "match-1", "draft_answer" to "Bản nháp đang gõ dở"),
        )
        val viewModel = InterviewViewModel(
            savedStateHandle = savedState,
            interviewRepository = repo,
        )

        viewModel.startSession()
        advanceUntilIdle()

        assertEquals(false, repo.lastForceNew)
        assertEquals(2, viewModel.uiState.value.currentTurn)
        assertEquals(3, viewModel.uiState.value.messages.size)
        assertEquals("Bản nháp đang gõ dở", viewModel.uiState.value.draftAnswer)

        viewModel.retryLoadSession()
        advanceUntilIdle()
        assertEquals(false, repo.lastForceNew)

        viewModel.startSession(forceRestart = true)
        advanceUntilIdle()
        assertEquals(true, repo.lastForceNew)
        assertEquals("", viewModel.uiState.value.draftAnswer)
    }

    companion object {
        private fun sampleSession(): InterviewSession = InterviewSession(
            id = "sess-1", userId = "user-1", profileId = "prof-1", matchId = "match-1",
            jobPostingId = "jp-1", companyName = "MoMo", jobTitle = "Fresher Android",
            status = InterviewSessionStatus.IN_PROGRESS, totalTurns = 5, currentTurn = 1,
            focusAreas = listOf("Kotlin", "Hilt"), overallScore = null,
            rubricBreakdown = null, summaryFeedback = null,
            turns = listOf(
                InterviewTurn(
                    id = "turn-1", sessionId = "sess-1", turnNumber = 1,
                    role = InterviewTurnRole.INTERVIEWER,
                    content = "Trong dự án JobRadar, bạn quản lý state bằng StateFlow như thế nào?",
                    targetSkill = "Kotlin", turnFeedback = null, createdAt = null,
                ),
            ),
        )
    }
}
