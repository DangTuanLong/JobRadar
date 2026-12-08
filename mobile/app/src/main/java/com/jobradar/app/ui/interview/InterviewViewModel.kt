package com.jobradar.app.ui.interview

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.navigation.toRoute
import com.jobradar.app.R
import com.jobradar.app.core.network.AppResult
import com.jobradar.app.domain.model.InterviewInputMode
import com.jobradar.app.domain.model.InterviewTurnRole
import com.jobradar.app.domain.repository.InterviewRepository
import com.jobradar.app.ui.navigation.MockInterviewRoute
import dagger.hilt.android.lifecycle.HiltViewModel
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import javax.inject.Inject

private const val ARG_MATCH_ID = "matchId"
private const val ARG_COMPANY_NAME = "companyName"
private const val ARG_JOB_TITLE = "jobTitle"
private const val KEY_DRAFT_ANSWER = "draft_answer"
private const val DEFAULT_TOTAL_TURNS = 5

@HiltViewModel
class InterviewViewModel @Inject constructor(
    private val savedStateHandle: SavedStateHandle,
    private val interviewRepository: InterviewRepository,
) : ViewModel() {

    private val route: MockInterviewRoute = extractRoute(savedStateHandle)

    private val _uiState = MutableStateFlow(
        InterviewUiState(
            companyName = route.companyName,
            jobTitle = route.jobTitle,
            phase = InterviewPhase.Loading,
        ),
    )
    val uiState: StateFlow<InterviewUiState> = _uiState.asStateFlow()

    private var startJob: Job? = null
    private var streamJob: Job? = null
    private var voiceBaseDraft: String = ""

    fun startSession(forceRestart: Boolean = false) {
        val current = _uiState.value
        val alreadyLoaded = current.sessionId != null &&
            (current.phase == InterviewPhase.Active || current.phase == InterviewPhase.Completed)
        if (!forceRestart && alreadyLoaded) return
        loadOrCreateSession(forceNew = forceRestart)
    }

    fun retryLoadSession() {
        loadOrCreateSession(forceNew = false)
    }

    private fun loadOrCreateSession(forceNew: Boolean) {
        startJob?.cancel()
        streamJob?.cancel()
        voiceBaseDraft = ""
        if (forceNew) {
            savedStateHandle[KEY_DRAFT_ANSWER] = ""
        }
        val persistedDraft = if (forceNew) "" else savedStateHandle.get<String>(KEY_DRAFT_ANSWER).orEmpty()
        _uiState.value = InterviewUiState(
            companyName = route.companyName,
            jobTitle = route.jobTitle,
            phase = InterviewPhase.Loading,
            draftAnswer = persistedDraft,
        )

        startJob = viewModelScope.launch {
            when (
                val result = interviewRepository.createSession(
                    matchId = route.matchId,
                    totalTurns = DEFAULT_TOTAL_TURNS,
                    forceNew = forceNew,
                )
            ) {
                is AppResult.Success -> {
                    val baseState = result.data.toInterviewUiState(
                        fallbackCompany = route.companyName,
                        fallbackJobTitle = route.jobTitle,
                    )
                    _uiState.value = if (baseState.phase == InterviewPhase.Active && persistedDraft.isNotBlank()) {
                        baseState.copy(draftAnswer = persistedDraft)
                    } else {
                        baseState
                    }
                }

                is AppResult.Error -> _uiState.update { state ->
                    state.copy(
                        phase = InterviewPhase.Error(
                            messageRes = mapInterviewErrorRes(result.code, R.string.interview_error_start),
                            debugDetail = result.message,
                        ),
                    )
                }
            }
        }
    }

    fun onDraftAnswerChanged(text: String) {
        savedStateHandle[KEY_DRAFT_ANSWER] = text
        _uiState.update { state ->
            state.copy(
                draftAnswer = text,
                usedVoiceForDraft = if (text.isBlank()) false else state.usedVoiceForDraft,
                streamErrorRes = null,
                streamErrorDetail = null,
            )
        }
    }

    fun onVoiceListeningStarted() {
        voiceBaseDraft = _uiState.value.draftAnswer.trim()
    }

    fun onVoiceTranscript(transcript: String, isFinal: Boolean) {
        val clean = transcript.trim()
        if (clean.isEmpty()) return
        val combined = if (voiceBaseDraft.isBlank()) clean else "$voiceBaseDraft $clean"
        if (isFinal) {
            voiceBaseDraft = combined
        }
        savedStateHandle[KEY_DRAFT_ANSWER] = combined
        _uiState.update { state ->
            state.copy(
                draftAnswer = combined,
                usedVoiceForDraft = true,
                streamErrorRes = null,
                streamErrorDetail = null,
            )
        }
    }

    fun submitAnswer() {
        val snapshot = _uiState.value
        val sessionId = snapshot.sessionId ?: return
        if (snapshot.phase != InterviewPhase.Active || snapshot.isStreamingReply) return

        val cleanAnswer = snapshot.draftAnswer.trim()
        if (cleanAnswer.length < 2) {
            _uiState.update { it.copy(streamErrorRes = R.string.interview_error_empty_answer) }
            return
        }

        val inputMode = if (snapshot.usedVoiceForDraft) {
            InterviewInputMode.VOICE
        } else {
            InterviewInputMode.TEXT
        }
        val candidateTurnNo = snapshot.currentTurn
        val candidateId = "candidate-$candidateTurnNo-${snapshot.messages.size}"
        val streamingReplyId = "interviewer-stream-${candidateTurnNo + 1}-${snapshot.messages.size}"
        val candidateMsg = InterviewMessageItem(
            id = candidateId,
            turnNumber = candidateTurnNo,
            role = InterviewTurnRole.CANDIDATE,
            content = cleanAnswer,
        )
        val streamingPlaceholder = InterviewMessageItem(
            id = streamingReplyId,
            turnNumber = (candidateTurnNo + 1).coerceAtMost(snapshot.totalTurns),
            role = InterviewTurnRole.INTERVIEWER,
            content = "",
            isStreaming = true,
        )

        voiceBaseDraft = ""
        savedStateHandle[KEY_DRAFT_ANSWER] = ""
        _uiState.update { state ->
            state.copy(
                messages = state.messages + candidateMsg + streamingPlaceholder,
                draftAnswer = "",
                usedVoiceForDraft = false,
                isStreamingReply = true,
                streamErrorRes = null,
                streamErrorDetail = null,
            )
        }

        streamJob?.cancel()
        streamJob = viewModelScope.launch {
            interviewRepository.streamTurn(
                sessionId = sessionId,
                answerText = cleanAnswer,
                inputMode = inputMode,
            ).collect { event ->
                _uiState.update { state ->
                    val nextState = state.reduceStreamEvent(
                        event = event,
                        candidateId = candidateId,
                        streamingReplyId = streamingReplyId,
                        originalAnswer = cleanAnswer,
                        usedVoice = inputMode == InterviewInputMode.VOICE,
                    )
                    if (nextState.draftAnswer != state.draftAnswer) {
                        savedStateHandle[KEY_DRAFT_ANSWER] = nextState.draftAnswer
                    }
                    nextState
                }
            }
            _uiState.update { state ->
                if (state.isStreamingReply) state.copy(isStreamingReply = false) else state
            }
        }
    }

    fun cancelActiveStream() {
        streamJob?.cancel()
        streamJob = null
        _uiState.update { state -> state.copy(isStreamingReply = false) }
    }

    override fun onCleared() {
        super.onCleared()
        startJob?.cancel()
        streamJob?.cancel()
    }

    private fun extractRoute(savedStateHandle: SavedStateHandle): MockInterviewRoute =
        try {
            savedStateHandle.toRoute()
        } catch (e: RuntimeException) {
            val matchId = savedStateHandle.get<String>(ARG_MATCH_ID)
            val company = savedStateHandle.get<String>(ARG_COMPANY_NAME).orEmpty()
            val title = savedStateHandle.get<String>(ARG_JOB_TITLE).orEmpty()
            if (matchId != null) {
                MockInterviewRoute(matchId = matchId, companyName = company, jobTitle = title)
            } else {
                throw e
            }
        }
}
