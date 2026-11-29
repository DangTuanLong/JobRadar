package com.jobradar.app.ui.interview

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import androidx.annotation.StringRes
import com.jobradar.app.R
import java.util.logging.Level
import java.util.logging.Logger

private const val VIETNAMESE_LOCALE_TAG = "vi-VN"

private val speechLogger = Logger.getLogger("SpeechInputHelper")

sealed interface SpeechInputStatus {
    data object Idle : SpeechInputStatus
    data object Listening : SpeechInputStatus
    data object Unavailable : SpeechInputStatus
    data class Error(
        @param:StringRes val messageRes: Int,
    ) : SpeechInputStatus
}

class SpeechInputController(
    private val context: Context,
    private val onStatusChanged: (SpeechInputStatus) -> Unit,
    private val onTranscript: (text: String, isFinal: Boolean) -> Unit,
) {
    private var recognizer: SpeechRecognizer? = null
    private var isListening: Boolean = false

    fun isAvailable(): Boolean = runCatching {
        SpeechRecognizer.isRecognitionAvailable(context)
    }.onFailure { err ->
        speechLogger.log(Level.WARNING, "Failed to query SpeechRecognizer availability", err)
    }.getOrDefault(false)

    fun startListening() {
        if (isListening) return
        if (!isAvailable()) {
            onStatusChanged(SpeechInputStatus.Unavailable)
            return
        }

        val activeRecognizer = ensureRecognizer()
        if (activeRecognizer == null) {
            onStatusChanged(SpeechInputStatus.Unavailable)
            return
        }

        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(
                RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM,
            )
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, VIETNAMESE_LOCALE_TAG)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, VIETNAMESE_LOCALE_TAG)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        }

        runCatching {
            activeRecognizer.startListening(intent)
            isListening = true
            onStatusChanged(SpeechInputStatus.Listening)
        }.onFailure { err ->
            speechLogger.log(Level.WARNING, "Failed to start SpeechRecognizer", err)
            isListening = false
            onStatusChanged(SpeechInputStatus.Error(R.string.interview_voice_error_generic))
        }
    }

    fun stopListening() {
        if (!isListening) return
        isListening = false
        runCatching {
            recognizer?.stopListening()
        }.onFailure { err ->
            speechLogger.log(Level.WARNING, "Failed to stop SpeechRecognizer cleanly", err)
        }
        onStatusChanged(SpeechInputStatus.Idle)
    }

    fun destroy() {
        isListening = false
        val current = recognizer
        recognizer = null
        if (current != null) {
            runCatching {
                current.cancel()
                current.destroy()
            }.onFailure { err ->
                speechLogger.log(Level.WARNING, "Failed to destroy SpeechRecognizer", err)
            }
        }
    }

    private fun ensureRecognizer(): SpeechRecognizer? {
        recognizer?.let { return it }
        val created = runCatching {
            SpeechRecognizer.createSpeechRecognizer(context)
        }.onFailure { err ->
            speechLogger.log(Level.WARNING, "Unable to create SpeechRecognizer", err)
        }.getOrNull() ?: return null

        created.setRecognitionListener(createListener())
        recognizer = created
        return created
    }

    private fun createListener(): RecognitionListener = object : RecognitionListener {
        override fun onReadyForSpeech(params: Bundle?) {
            isListening = true
            onStatusChanged(SpeechInputStatus.Listening)
        }

        override fun onBeginningOfSpeech() = Unit
        override fun onRmsChanged(rmsdB: Float) = Unit
        override fun onBufferReceived(buffer: ByteArray?) = Unit

        override fun onEndOfSpeech() {
            isListening = false
        }

        override fun onError(error: Int) {
            isListening = false
            speechLogger.log(Level.INFO, "SpeechRecognizer error code=$error")
            val messageRes = when (error) {
                SpeechRecognizer.ERROR_NO_MATCH,
                SpeechRecognizer.ERROR_SPEECH_TIMEOUT,
                -> R.string.interview_voice_error_no_match

                SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS,
                -> R.string.interview_voice_permission_denied

                else -> R.string.interview_voice_error_generic
            }
            onStatusChanged(SpeechInputStatus.Error(messageRes))
        }

        override fun onResults(results: Bundle?) {
            isListening = false
            val best = results
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                ?.trim()
            if (!best.isNullOrEmpty()) {
                onTranscript(best, true)
            }
            onStatusChanged(SpeechInputStatus.Idle)
        }

        override fun onPartialResults(partialResults: Bundle?) {
            val partial = partialResults
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                ?.trim()
            if (!partial.isNullOrEmpty()) {
                onTranscript(partial, false)
            }
        }

        override fun onEvent(eventType: Int, params: Bundle?) = Unit
    }
}
