package com.jobradar.app.domain.usecase

import com.jobradar.app.domain.model.MatchResult
import java.util.Locale
import kotlin.math.roundToInt

data class WhatIfScoreProjection(
    val originalMatchScore: Int,
    val projectedMatchScore: Int,
    val originalSkillsScore: Int,
    val projectedSkillsScore: Int,
    val selectedMissingCount: Int,
    val totalMissingCount: Int,
) {
    val matchScoreDelta: Int
        get() = (projectedMatchScore - originalMatchScore).coerceAtLeast(0)

    val skillsScoreDelta: Int
        get() = (projectedSkillsScore - originalSkillsScore).coerceAtLeast(0)

    val isSimulating: Boolean
        get() = selectedMissingCount > 0 && totalMissingCount > 0
}

object WhatIfScoreCalculator {
    private const val SKILL_WEIGHT = 0.50
    private const val EXPERIENCE_WEIGHT = 0.25
    private const val PROJECTS_WEIGHT = 0.25
    private const val MAX_SCORE = 100

    fun calculate(
        match: MatchResult,
        simulatedLearnedSkills: Set<String>,
    ): WhatIfScoreProjection {
        val missingPool = match.missingSkills
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .distinctBy { it.lowercase(Locale.ROOT) }
        val totalMissing = missingPool.size

        val origMatch = match.matchScore.coerceIn(0, MAX_SCORE)
        val origSkills = match.scoreBreakdown.skills.coerceIn(0, MAX_SCORE)
        val expScore = match.scoreBreakdown.experience.coerceIn(0, MAX_SCORE)
        val projScore = match.scoreBreakdown.projects.coerceIn(0, MAX_SCORE)

        if (totalMissing == 0 || simulatedLearnedSkills.isEmpty()) {
            return WhatIfScoreProjection(
                originalMatchScore = origMatch,
                projectedMatchScore = origMatch,
                originalSkillsScore = origSkills,
                projectedSkillsScore = origSkills,
                selectedMissingCount = 0,
                totalMissingCount = totalMissing,
            )
        }

        val selectedKeys = simulatedLearnedSkills
            .map { it.trim().lowercase(Locale.ROOT) }
            .filter { it.isNotEmpty() }
            .toSet()
        val selectedCount = missingPool.count { it.lowercase(Locale.ROOT) in selectedKeys }

        if (selectedCount == 0) {
            return WhatIfScoreProjection(
                originalMatchScore = origMatch,
                projectedMatchScore = origMatch,
                originalSkillsScore = origSkills,
                projectedSkillsScore = origSkills,
                selectedMissingCount = 0,
                totalMissingCount = totalMissing,
            )
        }

        val ratio = selectedCount.toDouble() / totalMissing.toDouble()
        val projectedSkills = (origSkills + (MAX_SCORE - origSkills) * ratio)
            .roundToInt()
            .coerceIn(origSkills, MAX_SCORE)
        val weightedTotal = (
            SKILL_WEIGHT * projectedSkills +
                EXPERIENCE_WEIGHT * expScore +
                PROJECTS_WEIGHT * projScore
            ).roundToInt()
        val projectedMatch = weightedTotal.coerceIn(origMatch, MAX_SCORE)

        return WhatIfScoreProjection(
            originalMatchScore = origMatch,
            projectedMatchScore = projectedMatch,
            originalSkillsScore = origSkills,
            projectedSkillsScore = projectedSkills,
            selectedMissingCount = selectedCount,
            totalMissingCount = totalMissing,
        )
    }
}
