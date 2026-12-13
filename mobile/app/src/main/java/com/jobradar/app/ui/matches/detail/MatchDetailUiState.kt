package com.jobradar.app.ui.matches.detail

import androidx.annotation.StringRes
import com.jobradar.app.domain.model.CvTailorSuggestion
import com.jobradar.app.domain.model.MatchResult
import com.jobradar.app.domain.model.SkillAssessment
import com.jobradar.app.domain.usecase.WhatIfScoreCalculator
import com.jobradar.app.domain.usecase.WhatIfScoreProjection

sealed interface CvTailorUiState {
    data object Idle : CvTailorUiState

    data object Loading : CvTailorUiState

    data class Success(val suggestion: CvTailorSuggestion) : CvTailorUiState

    data class Error(
        @param:StringRes val messageRes: Int,
        val detailMessage: String? = null,
    ) : CvTailorUiState
}

sealed interface MatchDetailUiState {
    data object Loading : MatchDetailUiState

    data class Loaded(
        val match: MatchResult,
        val simulatedLearnedSkills: Set<String> = emptySet(),
        val whatIfProjection: WhatIfScoreProjection = WhatIfScoreCalculator.calculate(
            match = match,
            simulatedLearnedSkills = simulatedLearnedSkills,
        ),
        val tailorState: CvTailorUiState = CvTailorUiState.Idle,
        val inspectedSkillName: String? = null,
    ) : MatchDetailUiState {
        val projectedScore: Int
            get() = whatIfProjection.projectedMatchScore

        val inspectedSkillAssessment: SkillAssessment?
            get() = inspectedSkillName?.let { match.findSkillAssessment(it) }
    }

    data class Error(@param:StringRes val messageRes: Int) : MatchDetailUiState
}
