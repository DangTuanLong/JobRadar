package com.jobradar.app.data.repository

import com.jobradar.app.domain.model.SignUpOutcome
import dagger.Lazy
import io.github.jan.supabase.SupabaseClient
import io.github.jan.supabase.auth.Auth
import io.github.jan.supabase.auth.SignOutScope
import io.github.jan.supabase.auth.auth
import io.github.jan.supabase.auth.providers.builtin.Email
import io.github.jan.supabase.auth.status.SessionStatus
import io.github.jan.supabase.auth.user.UserSession
import io.github.jan.supabase.exceptions.RestException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
import java.util.logging.Level
import java.util.logging.Logger
import javax.inject.Inject
import javax.inject.Singleton
import kotlin.time.Clock
import kotlin.time.Duration.Companion.seconds
import kotlin.time.ExperimentalTime

private val TOKEN_EXPIRY_LEEWAY = 60.seconds
private const val TOKEN_REFRESH_TIMEOUT_MILLIS = 10_000L
private const val HTTP_TOO_MANY_REQUESTS = 429

private val gatewayLogger = Logger.getLogger("SupabaseAuthGateway")

/**
 * Thin wrapper around Supabase Auth SDK calls so [AuthRepositoryImpl] can be unit-tested offline.
 */
interface SupabaseAuthGateway {
    val sessionStatus: Flow<SessionStatus>

    suspend fun signInWithEmail(email: String, password: String)

    suspend fun signUpWithEmail(email: String, password: String): SignUpOutcome

    suspend fun signOutRemote()

    suspend fun clearLocalSession()

    fun currentAccessTokenOrNull(): String?

    suspend fun loadPersistedSessionOrNull(): UserSession? = null

    suspend fun validAccessTokenOrNull(): String? = currentAccessTokenOrNull()

    suspend fun forceRefreshAccessToken(failedAccessToken: String?): String? = null
}

@Singleton
@OptIn(ExperimentalTime::class)
class SupabaseAuthGatewayImpl @Inject constructor(
    private val supabase: Lazy<SupabaseClient>,
) : SupabaseAuthGateway {

    private val refreshMutex = Mutex()

    override val sessionStatus: Flow<SessionStatus>
        get() = supabase.get().auth.sessionStatus

    override suspend fun signInWithEmail(email: String, password: String) {
        supabase.get().auth.signInWith(Email) {
            this.email = email
            this.password = password
        }
    }

    override suspend fun signUpWithEmail(email: String, password: String): SignUpOutcome {
        val auth = supabase.get().auth
        auth.signUpWith(Email) {
            this.email = email
            this.password = password
        }
        return if (auth.currentSessionOrNull() != null) {
            SignUpOutcome.SIGNED_IN
        } else {
            SignUpOutcome.CONFIRMATION_REQUIRED
        }
    }

    override suspend fun signOutRemote() {
        supabase.get().auth.signOut(scope = SignOutScope.LOCAL)
    }

    /**
     * In supabase-kt 3.2.6, `auth.signOut(SignOutScope.LOCAL)` still sends `POST /logout` when a
     * session exists in memory. `clearSession()` clears stored tokens without any network call.
     */
    override suspend fun clearLocalSession() {
        supabase.get().auth.clearSession()
    }

    override fun currentAccessTokenOrNull(): String? =
        supabase.get().auth.currentAccessTokenOrNull()

    override suspend fun loadPersistedSessionOrNull(): UserSession? {
        val auth = supabase.get().auth
        auth.awaitInitialization()
        return auth.currentSessionOrNull() ?: auth.sessionManager.loadSession()
    }

    override suspend fun validAccessTokenOrNull(): String? {
        val auth = supabase.get().auth
        auth.awaitInitialization()
        val activeSession = auth.currentSessionOrNull()
        if (activeSession != null && !isExpiringSoon(activeSession)) {
            return activeSession.accessToken
        }

        val persisted = activeSession ?: auth.sessionManager.loadSession() ?: return null
        return refreshUnderLock(auth = auth, staleAccessToken = persisted.accessToken)
            ?: activeSession?.takeIf { it.expiresAt > Clock.System.now() }?.accessToken
    }

    override suspend fun forceRefreshAccessToken(failedAccessToken: String?): String? {
        val auth = supabase.get().auth
        auth.awaitInitialization()
        return refreshUnderLock(auth = auth, staleAccessToken = failedAccessToken)
    }

    private suspend fun refreshUnderLock(
        auth: Auth,
        staleAccessToken: String?,
    ): String? = refreshMutex.withLock {
        val latest = auth.currentSessionOrNull()
        if (
            latest != null &&
            latest.accessToken.isNotBlank() &&
            latest.accessToken != staleAccessToken &&
            !isExpiringSoon(latest)
        ) {
            return@withLock latest.accessToken
        }

        val sourceSession = latest ?: auth.sessionManager.loadSession() ?: return@withLock null
        val refreshToken = sourceSession.refreshToken.trim()
        if (refreshToken.isEmpty()) {
            auth.clearSession()
            return@withLock null
        }

        try {
            val refreshed = withTimeoutOrNull(TOKEN_REFRESH_TIMEOUT_MILLIS) {
                auth.refreshSession(refreshToken)
            } ?: return@withLock null

            auth.importSession(refreshed)
            refreshed.accessToken
        } catch (e: CancellationException) {
            throw e
        } catch (e: RestException) {
            if (e.statusCode in 400..499 && e.statusCode != HTTP_TOO_MANY_REQUESTS) {
                gatewayLogger.log(
                    Level.INFO,
                    "Refresh token rejected by Supabase (${e.statusCode}); clearing local session",
                )
                auth.clearSession()
            } else {
                gatewayLogger.log(
                    Level.WARNING,
                    "Transient Supabase error (${e.statusCode}) while refreshing session",
                    e,
                )
            }
            null
        } catch (e: Exception) {
            gatewayLogger.log(Level.WARNING, "Network failure while refreshing Supabase session", e)
            null
        }
    }

    private fun isExpiringSoon(session: UserSession): Boolean =
        (session.expiresAt - Clock.System.now()) <= TOKEN_EXPIRY_LEEWAY
}
