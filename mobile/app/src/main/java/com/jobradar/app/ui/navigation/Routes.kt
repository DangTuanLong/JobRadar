package com.jobradar.app.ui.navigation

import kotlinx.serialization.Serializable

@Serializable
data object SplashRoute

@Serializable
data object LoginRoute

@Serializable
data object RegisterRoute

@Serializable
data object MainShellRoute

@Serializable
data object ScanCvTabRoute

@Serializable
data object SuggestionsTabRoute

@Serializable
data object ProfileTabRoute

@Serializable
data class MatchDetailRoute(
    val jobId: String,
    val matchId: String,
)

@Serializable
data class MockInterviewRoute(
    val matchId: String,
    val companyName: String,
    val jobTitle: String,
)
