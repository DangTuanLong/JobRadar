package com.jobradar.app.core.network

import kotlinx.coroutines.runBlocking
import okhttp3.Authenticator
import okhttp3.Request
import okhttp3.Response
import okhttp3.Route
import javax.inject.Inject
import javax.inject.Singleton

private const val MAX_AUTH_ATTEMPTS = 2

/**
 * Transparently refreshes an expired Supabase JWT upon receiving HTTP 401 and replays the request
 * at most once so users are never prompted to log in again while their refresh token remains valid.
 */
@Singleton
class TokenRefreshAuthenticator @Inject constructor(
    private val tokenProvider: SessionTokenProvider,
) : Authenticator {

    override fun authenticate(route: Route?, response: Response): Request? {
        if (priorResponseCount(response) >= MAX_AUTH_ATTEMPTS) {
            return null
        }

        val authHeader = response.request.header(NetworkConstants.HEADER_AUTHORIZATION)
            ?: return null
        val failedToken = authHeader
            .removePrefix(NetworkConstants.BEARER_PREFIX)
            .trim()
            .takeIf { it.isNotEmpty() }

        val refreshedToken = runBlocking {
            tokenProvider.refreshAccessToken(failedToken)
        }?.trim()

        if (refreshedToken.isNullOrEmpty() || refreshedToken == failedToken) {
            return null
        }

        return response.request.newBuilder()
            .header(
                NetworkConstants.HEADER_AUTHORIZATION,
                "${NetworkConstants.BEARER_PREFIX}$refreshedToken",
            )
            .build()
    }

    private fun priorResponseCount(response: Response): Int {
        var count = 1
        var cursor = response.priorResponse
        while (cursor != null) {
            count++
            cursor = cursor.priorResponse
        }
        return count
    }
}
