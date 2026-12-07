package com.jobradar.app.core.network

/**
 * Supplies and refreshes the active bearer access token for authenticated backend requests.
 */
fun interface SessionTokenProvider {
    fun currentAccessToken(): String?

    /**
     * Returns a non-expired access token, refreshing the persisted session beforehand if needed.
     */
    suspend fun validAccessToken(): String? = currentAccessToken()

    /**
     * Forces a session refresh after an HTTP 401 response and returns the new access token.
     */
    suspend fun refreshAccessToken(failedToken: String?): String? = null
}
