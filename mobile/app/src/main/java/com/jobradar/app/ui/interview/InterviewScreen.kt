package com.jobradar.app.ui.interview

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.core.content.ContextCompat
import androidx.hilt.lifecycle.viewmodel.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.jobradar.app.R
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun InterviewScreen(
    onNavigateBack: () -> Unit,
    modifier: Modifier = Modifier,
    viewModel: InterviewViewModel = hiltViewModel(),
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }
    val context = LocalContext.current
    val resources = LocalResources.current
    val coroutineScope = rememberCoroutineScope()
    var speechStatus by remember { mutableStateOf<SpeechInputStatus>(SpeechInputStatus.Idle) }

    val latestTranscriptHandler by rememberUpdatedState(viewModel::onVoiceTranscript)
    val speechController = remember(context) {
        SpeechInputController(
            context = context,
            onStatusChanged = { status ->
                speechStatus = status
                when (status) {
                    SpeechInputStatus.Unavailable -> coroutineScope.launch {
                        snackbarHostState.showSnackbar(
                            resources.getString(R.string.interview_voice_unavailable),
                        )
                    }

                    is SpeechInputStatus.Error -> coroutineScope.launch {
                        snackbarHostState.showSnackbar(resources.getString(status.messageRes))
                    }

                    SpeechInputStatus.Idle,
                    SpeechInputStatus.Listening,
                    -> Unit
                }
            },
            onTranscript = { text, isFinal -> latestTranscriptHandler(text, isFinal) },
        )
    }

    DisposableEffect(speechController, viewModel) {
        onDispose {
            speechController.destroy()
            viewModel.cancelActiveStream()
        }
    }

    LaunchedEffect(viewModel) {
        viewModel.startSession()
    }

    val startVoiceInput = {
        viewModel.onVoiceListeningStarted()
        speechController.startListening()
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission(),
    ) { granted ->
        if (granted) {
            startVoiceInput()
        } else {
            coroutineScope.launch {
                snackbarHostState.showSnackbar(
                    resources.getString(R.string.interview_voice_permission_denied),
                )
            }
        }
    }

    val onToggleVoice: () -> Unit = {
        if (speechStatus == SpeechInputStatus.Listening) {
            speechController.stopListening()
        } else {
            val hasPermission = ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.RECORD_AUDIO,
            ) == PackageManager.PERMISSION_GRANTED
            if (hasPermission) {
                startVoiceInput()
            } else {
                permissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
            }
        }
    }

    Scaffold(
        modifier = modifier,
        snackbarHost = { SnackbarHost(hostState = snackbarHostState) },
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            text = uiState.jobTitle.ifBlank {
                                stringResource(R.string.interview_screen_title)
                            },
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.titleMedium,
                        )
                        val progressSubtitle = when (uiState.phase) {
                            InterviewPhase.Completed -> stringResource(
                                R.string.interview_status_completed,
                            )
                            else -> stringResource(
                                R.string.interview_turn_progress,
                                uiState.currentTurn,
                                uiState.totalTurns,
                            )
                        }
                        val companyPrefix = uiState.companyName.takeIf { it.isNotBlank() }
                        Text(
                            text = if (companyPrefix != null) {
                                "$companyPrefix • $progressSubtitle"
                            } else {
                                progressSubtitle
                            },
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                },
                navigationIcon = {
                    IconButton(
                        onClick = {
                            speechController.stopListening()
                            viewModel.cancelActiveStream()
                            onNavigateBack()
                        },
                    ) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = stringResource(R.string.auth_back_cd),
                        )
                    }
                },
                actions = {
                    if (uiState.phase == InterviewPhase.Active && !uiState.isStreamingReply) {
                        IconButton(
                            onClick = {
                                speechController.stopListening()
                                viewModel.startSession(forceRestart = true)
                            },
                        ) {
                            Icon(
                                imageVector = Icons.Filled.Refresh,
                                contentDescription = stringResource(
                                    R.string.interview_action_restart_cd,
                                ),
                            )
                        }
                    }
                },
            )
        },
        bottomBar = {
            if (uiState.phase == InterviewPhase.Active) {
                InterviewVoiceComposer(
                    draftAnswer = uiState.draftAnswer,
                    usedVoiceForDraft = uiState.usedVoiceForDraft,
                    isStreamingReply = uiState.isStreamingReply,
                    canSubmit = uiState.canSubmitAnswer,
                    speechStatus = speechStatus,
                    onDraftChanged = viewModel::onDraftAnswerChanged,
                    onToggleVoice = onToggleVoice,
                    onSubmitAnswer = {
                        speechController.stopListening()
                        viewModel.submitAnswer()
                    },
                )
            }
        },
    ) { innerPadding ->
        InterviewContent(
            uiState = uiState,
            onRetryStart = viewModel::retryLoadSession,
            onPracticeAgain = { viewModel.startSession(forceRestart = true) },
            modifier = Modifier.padding(innerPadding),
        )
    }
}
