package com.jobradar.app.core.network

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test

class AuthInterceptorTest {

    private lateinit var server: MockWebServer
    private var currentToken: String? = null
    private var refreshedToken: String? = null
    private var refreshCalls: Int = 0
    private lateinit var client: OkHttpClient

    private val fakeTokenProvider = object : SessionTokenProvider {
        override fun currentAccessToken(): String? = currentToken

        override suspend fun validAccessToken(): String? = currentToken

        override suspend fun refreshAccessToken(failedToken: String?): String? {
            refreshCalls++
            currentToken = refreshedToken
            return refreshedToken
        }
    }

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        refreshCalls = 0
        refreshedToken = null
        client = OkHttpClient.Builder()
            .addInterceptor(AuthInterceptor(fakeTokenProvider))
            .authenticator(TokenRefreshAuthenticator(fakeTokenProvider))
            .build()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun `attaches Bearer token header when token is present`() {
        currentToken = "jwt-token-abc"
        server.enqueue(MockResponse().setResponseCode(200))

        executeRequest(expectedStatus = 200)

        val recorded = server.takeRequest()
        assertEquals("Bearer jwt-token-abc", recorded.getHeader("Authorization"))
    }

    @Test
    fun `trims surrounding whitespace before attaching Bearer token`() {
        currentToken = "  jwt-token-trimmed  "
        server.enqueue(MockResponse().setResponseCode(200))

        executeRequest(expectedStatus = 200)

        val recorded = server.takeRequest()
        assertEquals("Bearer jwt-token-trimmed", recorded.getHeader("Authorization"))
    }

    @Test
    fun `omits Authorization header when token is null`() {
        currentToken = null
        server.enqueue(MockResponse().setResponseCode(200))

        executeRequest(expectedStatus = 200)

        val recorded = server.takeRequest()
        assertNull(recorded.getHeader("Authorization"))
    }

    @Test
    fun `omits Authorization header when token is empty`() {
        currentToken = ""
        server.enqueue(MockResponse().setResponseCode(200))

        executeRequest(expectedStatus = 200)

        val recorded = server.takeRequest()
        assertNull(recorded.getHeader("Authorization"))
    }

    @Test
    fun `omits Authorization header when token is blank whitespace`() {
        currentToken = "   "
        server.enqueue(MockResponse().setResponseCode(200))

        executeRequest(expectedStatus = 200)

        val recorded = server.takeRequest()
        assertNull(recorded.getHeader("Authorization"))
    }

    @Test
    fun `automatically refreshes expired token on HTTP 401 and replays request once`() {
        currentToken = "expired-jwt-1"
        refreshedToken = "fresh-jwt-2"
        server.enqueue(MockResponse().setResponseCode(401))
        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"ok":true}"""))

        executeRequest(expectedStatus = 200)

        assertEquals(1, refreshCalls)
        assertEquals(2, server.requestCount)
        val firstAttempt = server.takeRequest()
        val retryAttempt = server.takeRequest()
        assertEquals("Bearer expired-jwt-1", firstAttempt.getHeader("Authorization"))
        assertEquals("Bearer fresh-jwt-2", retryAttempt.getHeader("Authorization"))
    }

    @Test
    fun `stops retrying when refreshed token also receives HTTP 401`() {
        currentToken = "expired-jwt-1"
        refreshedToken = "still-rejected-jwt-2"
        server.enqueue(MockResponse().setResponseCode(401))
        server.enqueue(MockResponse().setResponseCode(401))

        executeRequest(expectedStatus = 401)

        assertEquals(1, refreshCalls)
        assertEquals(2, server.requestCount)
    }

    private fun executeRequest(expectedStatus: Int) {
        val request = Request.Builder()
            .url(server.url("/api/v1/matches/123/tailor-cv"))
            .get()
            .build()
        client.newCall(request).execute().use { response ->
            assertEquals(expectedStatus, response.code)
        }
    }
}
