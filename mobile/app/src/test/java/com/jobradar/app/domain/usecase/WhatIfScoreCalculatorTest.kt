package com.jobradar.app.domain.usecase

import com.jobradar.app.domain.model.MatchResult
import com.jobradar.app.domain.model.ScoreBreakdown
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WhatIfScoreCalculatorTest {

    @Test
    fun `empty missingSkills keeps original score unchanged`() {
        val match = sampleMatch(
            matchScore = 82,
            skills = 80,
            experience = 84,
            projects = 84,
            missingSkills = emptyList(),
        )

        val projection = WhatIfScoreCalculator.calculate(match, setOf("Ktor"))

        assertEquals(82, projection.projectedMatchScore)
        assertEquals(80, projection.projectedSkillsScore)
        assertEquals(0, projection.selectedMissingCount)
        assertEquals(0, projection.totalMissingCount)
        assertFalse(projection.isSimulating)
    }

    @Test
    fun `no selected skills keeps original score unchanged`() {
        val match = sampleMatch(
            matchScore = 72,
            skills = 60,
            experience = 80,
            projects = 88,
            missingSkills = listOf("Ktor", "GraphQL"),
        )

        val projection = WhatIfScoreCalculator.calculate(match, emptySet())

        assertEquals(72, projection.projectedMatchScore)
        assertEquals(60, projection.projectedSkillsScore)
        assertEquals(0, projection.matchScoreDelta)
        assertFalse(projection.isSimulating)
    }

    @Test
    fun `partial and full missing skill selection interpolates linearly`() {
        val match = sampleMatch(
            matchScore = 72,
            skills = 60,
            experience = 80,
            projects = 88,
            missingSkills = listOf("Ktor", "GraphQL"),
        )

        val half = WhatIfScoreCalculator.calculate(match, setOf("ktor"))
        assertEquals(80, half.projectedSkillsScore)
        assertEquals(82, half.projectedMatchScore)
        assertEquals(10, half.matchScoreDelta)
        assertEquals(1, half.selectedMissingCount)
        assertTrue(half.isSimulating)

        val full = WhatIfScoreCalculator.calculate(match, setOf("Ktor", "GraphQL"))
        assertEquals(100, full.projectedSkillsScore)
        assertEquals(92, full.projectedMatchScore)
        assertEquals(20, full.matchScoreDelta)
        assertEquals(2, full.selectedMissingCount)
    }

    @Test
    fun `unknown skills are ignored and projected score never drops below original or exceeds 100`() {
        val nearMax = sampleMatch(
            matchScore = 99,
            skills = 99,
            experience = 100,
            projects = 100,
            missingSkills = listOf("Docker"),
        )

        val unknownOnly = WhatIfScoreCalculator.calculate(nearMax, setOf("Rust"))
        assertEquals(99, unknownOnly.projectedMatchScore)
        assertFalse(unknownOnly.isSimulating)

        val capped = WhatIfScoreCalculator.calculate(nearMax, setOf("Docker"))
        assertEquals(100, capped.projectedSkillsScore)
        assertEquals(100, capped.projectedMatchScore)

        val floorGuard = sampleMatch(
            matchScore = 95,
            skills = 60,
            experience = 70,
            projects = 70,
            missingSkills = listOf("Ktor", "CI/CD"),
        )
        val guarded = WhatIfScoreCalculator.calculate(floorGuard, setOf("Ktor"))
        assertTrue(guarded.projectedMatchScore >= floorGuard.matchScore)
        assertTrue(guarded.projectedMatchScore <= 100)
    }

    private fun sampleMatch(
        matchScore: Int,
        skills: Int,
        experience: Int,
        projects: Int,
        missingSkills: List<String>,
    ) = MatchResult(
        id = "m-1",
        jobId = "j-1",
        profileId = "p-1",
        companyId = "c-1",
        jobPostingId = "jp-1",
        companyName = "MoMo",
        companyWebsite = null,
        companyLocation = null,
        companyIndustry = null,
        companySizeRange = null,
        jobTitle = "Android Developer",
        jobLevel = "fresher",
        jobSourceUrl = null,
        matchScore = matchScore,
        scoreBreakdown = ScoreBreakdown(skills = skills, experience = experience, projects = projects),
        matchedSkills = listOf("Kotlin"),
        missingSkills = missingSkills,
        reasoning = null,
        webEvidence = emptyList(),
        createdAt = null,
    )
}
