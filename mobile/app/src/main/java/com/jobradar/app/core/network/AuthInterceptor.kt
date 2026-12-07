package com.jobradar.app.core.network

import kotlinx.coroutines.runBlocking
import okhttp3.Interceptor
import okhttp3.Response
import javax.inject.Inject

/**
 * Attaches a valid (proactively refreshed if expired) Supabase JWT access token to API requests.
 */
class AuthInterceptor @Inject constructor(
    private val tokenProvider: SessionTokenProvider,
) : Interceptor {

    override fun intercept(chain: Interceptor.Chain): Response {
        val originalRequest = chain.request()
        // OkHttp interceptors execute on OkHttp's background worker threads; runBlocking bridges
        // this synchronous Java framework callback directly to the suspending token provider.
        val token = runBlocking { tokenProvider.validAccessToken() }?.trim()
        if (token.isNullOrEmpty()) {
            return chain.proceed(originalRequest)
        }

        val authenticatedRequest = originalRequest.newBuilder()
            .header(
                NetworkConstants.HEADER_AUTHORIZATION,
                "${NetworkConstants.BEARER_PREFIX}$token",
            )
            .build()
        return chain.proceed(authenticatedRequest)
    }
}
