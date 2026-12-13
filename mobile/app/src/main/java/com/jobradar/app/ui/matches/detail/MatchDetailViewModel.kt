package com.jobradar.app.ui.matches.detail

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.navigation.toRoute
import com.jobradar.app.R
import com.jobradar.app.core.network.AppResult
import com.jobradar.app.domain.repository.MatchRepository
import com.jobradar.app.domain.usecase.WhatIfScoreCalculator
import com.jobradar.app.ui.matches.mapMatchErrorMessageRes
import com.jobradar.app.ui.navigation.MatchDetailRoute
import dagger.hilt.android.lifecycle.HiltViewModel
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.Locale
import javax.inject.Inject

private const val ARG_JOB_ID = "jobId"
private const val ARG_MATCH_ID = "matchId"

@HiltViewModel
class MatchDetailViewModel @Inject constructor(
    savedStateHandle: SavedStateHandle,
    private val matchRepository: MatchRepository,
) : ViewModel() {

    private val route: MatchDetailRoute = extractRoute(savedStateHandle)

    private val _uiState = MutableStateFlow<MatchDetailUiState>(MatchDetailUiState.Loading)
    val uiState: StateFlow<MatchDetailUiState> = _uiState.asStateFlow()

    private var loadJob: Job? = null
    private var tailorJob: Job? = null

    fun loadDetail() {
        loadJob?.cancel()
        tailorJob?.cancel()
        _uiState.value = MatchDetailUiState.Loading

        loadJob = viewModelScope.launch {
            when (
                val result = matchRepository.getMatchDetail(
                    jobId = route.jobId,
                    matchId = route.matchId,
                )
            ) {
                is AppResult.Success -> {
                    _uiState.value = MatchDetailUiState.Loaded(match = result.data)
                }

                is AppResult.Error -> {
                    _uiState.value = MatchDetailUiState.Error(mapMatchErrorMessageRes(result.code))
                }
            }
        }
    }

    fun toggleSimulatedSkill(skill: String) {
        val targetKey = skill.trim().lowercase(Locale.ROOT)
        if (targetKey.isEmpty()) return

        _uiState.update { current ->
            val loaded = current as? MatchDetailUiState.Loaded ?: return@update current
            val canonicalSkill = loaded.match.missingSkills.firstOrNull {
                it.trim().lowercase(Locale.ROOT) == targetKey
            } ?: return@update current

            val alreadySelected = loaded.simulatedLearnedSkills.any {
                it.trim().lowercase(Locale.ROOT) == targetKey
            }
            val updatedSkills = if (alreadySelected) {
                loaded.simulatedLearnedSkills.filterNot {
                    it.trim().lowercase(Locale.ROOT) == targetKey
                }.toSet()
            } else {
                loaded.simulatedLearnedSkills + canonicalSkill
            }
            loaded.copy(
                simulatedLearnedSkills = updatedSkills,
                whatIfProjection = WhatIfScoreCalculator.calculate(
                    match = loaded.match,
                    simulatedLearnedSkills = updatedSkills,
                ),
            )
        }
    }

    fun clearSimulatedSkills() {
        _uiState.update { current ->
            val loaded = current as? MatchDetailUiState.Loaded ?: return@update current
            if (loaded.simulatedLearnedSkills.isEmpty()) return@update current
            loaded.copy(
                simulatedLearnedSkills = emptySet(),
                whatIfProjection = WhatIfScoreCalculator.calculate(
                    match = loaded.match,
                    simulatedLearnedSkills = emptySet(),
                ),
            )
        }
    }

    fun inspectSkillEvidence(skillName: String) {
        val cleanName = skillName.trim()
        if (cleanName.isEmpty()) return
        _uiState.update { current ->
            val loaded = current as? MatchDetailUiState.Loaded ?: return@update current
            val matchedAssessment = loaded.match.findSkillAssessment(cleanName) ?: return@update current
            loaded.copy(inspectedSkillName = matchedAssessment.skillName)
        }
    }

    fun dismissSkillEvidence() {
        _uiState.update { current ->
            val loaded = current as? MatchDetailUiState.Loaded ?: return@update current
            if (loaded.inspectedSkillName == null) return@update current
            loaded.copy(inspectedSkillName = null)
        }
    }

    fun requestCvTailoring(forceRefresh: Boolean = false) {
        val snapshot = _uiState.value as? MatchDetailUiState.Loaded ?: return
        if (snapshot.tailorState is CvTailorUiState.Loading) return

        val targetMatchId = snapshot.match.id
        tailorJob?.cancel()
        _uiState.update { current ->
            val loaded = current as? MatchDetailUiState.Loaded ?: return@update current
            loaded.copy(tailorState = CvTailorUiState.Loading)
        }

        tailorJob = viewModelScope.launch {
            val nextTailorState = when (
                val result = matchRepository.tailorCvForMatch(
                    matchId = targetMatchId,
                    forceRefresh = forceRefresh,
                )
            ) {
                is AppResult.Success -> CvTailorUiState.Success(result.data)
                is AppResult.Error -> CvTailorUiState.Error(
                    messageRes = mapMatchErrorMessageRes(
                        code = result.code,
                        fallbackRes = R.string.match_detail_tailor_error,
                    ),
                    detailMessage = result.message,
                )
            }
            _uiState.update { current ->
                val loaded = current as? MatchDetailUiState.Loaded ?: return@update current
                if (loaded.match.id == targetMatchId) {
                    loaded.copy(tailorState = nextTailorState)
                } else {
                    current
                }
            }
        }
    }

    override fun onCleared() {
        super.onCleared()
        loadJob?.cancel()
        tailorJob?.cancel()
    }

    private fun extractRoute(savedStateHandle: SavedStateHandle): MatchDetailRoute =
        try {
            savedStateHandle.toRoute()
        } catch (e: RuntimeException) {
            // SavedStateHandle.toRoute() invokes Bundle.putCharSequence(), which is unmocked on pure JVM tests.
            val jobId = savedStateHandle.get<String>(ARG_JOB_ID)
            val matchId = savedStateHandle.get<String>(ARG_MATCH_ID)
            if (jobId != null && matchId != null) {
                MatchDetailRoute(jobId = jobId, matchId = matchId)
            } else {
                throw e
            }
        }
}
