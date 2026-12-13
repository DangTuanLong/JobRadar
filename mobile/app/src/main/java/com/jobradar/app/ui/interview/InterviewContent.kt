package com.jobradar.app.ui.interview

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.jobradar.app.BuildConfig
import com.jobradar.app.R
import com.jobradar.app.domain.model.InterviewTurnRole
import kotlinx.coroutines.launch

@Composable
fun InterviewContent(
    uiState: InterviewUiState,
    onRetryStart: () -> Unit,
    onPracticeAgain: () -> Unit,
    modifier: Modifier = Modifier,
) {
    when (val phase = uiState.phase) {
        InterviewPhase.Loading -> Box(
            modifier = modifier.fillMaxSize(),
            contentAlignment = Alignment.Center,
        ) {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
                modifier = Modifier.padding(24.dp),
            ) {
                CircularProgressIndicator()
                Text(
                    text = stringResource(R.string.interview_loading_session),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }

        is InterviewPhase.Error -> Box(
            modifier = modifier.fillMaxSize(),
            contentAlignment = Alignment.Center,
        ) {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
                modifier = Modifier.padding(24.dp),
            ) {
                Text(
                    text = stringResource(phase.messageRes),
                    style = MaterialTheme.typography.bodyLarge,
                    color = MaterialTheme.colorScheme.error,
                )
                if (BuildConfig.DEBUG && !phase.debugDetail.isNullOrBlank()) {
                    Text(
                        text = phase.debugDetail,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Button(onClick = onRetryStart) {
                    Text(text = stringResource(R.string.action_retry))
                }
            }
        }

        InterviewPhase.Active,
        InterviewPhase.Completed,
        -> {
            val listState = rememberLazyListState()
            val coroutineScope = rememberCoroutineScope()
            var highlightedTurnNumber by rememberSaveable { mutableStateOf<Int?>(null) }
            val lastContentLen = uiState.messages.lastOrNull()?.content?.length ?: 0
            LaunchedEffect(uiState.messages.size, lastContentLen, uiState.overallScore) {
                val totalItems = listState.layoutInfo.totalItemsCount
                if (totalItems > 0) {
                    listState.animateScrollToItem(totalItems - 1)
                }
            }

            val onScrollToTurn: (Int) -> Unit = { targetTurn ->
                val targetIndex = uiState.messages.indexOfFirst {
                    it.role == InterviewTurnRole.CANDIDATE && it.turnNumber == targetTurn
                }.takeIf { it >= 0 } ?: uiState.messages.indexOfFirst { it.turnNumber == targetTurn }
                if (targetIndex >= 0) {
                    highlightedTurnNumber = targetTurn
                    coroutineScope.launch { listState.animateScrollToItem(targetIndex) }
                }
            }

            LazyColumn(
                state = listState,
                modifier = modifier.fillMaxSize(),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                items(
                    items = uiState.messages,
                    key = { it.id },
                    contentType = { "interview_turn_bubble" },
                ) { item ->
                    InterviewChatBubble(
                        message = item,
                        isHighlighted = item.role == InterviewTurnRole.CANDIDATE &&
                            item.turnNumber == highlightedTurnNumber,
                    )
                }

                val streamErrorRes = uiState.streamErrorRes
                if (streamErrorRes != null) {
                    item(key = "stream_error_banner", contentType = "stream_error") {
                        Surface(
                            shape = RoundedCornerShape(12.dp),
                            color = MaterialTheme.colorScheme.errorContainer,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(
                                modifier = Modifier.padding(12.dp),
                                verticalArrangement = Arrangement.spacedBy(4.dp),
                            ) {
                                Text(
                                    text = stringResource(streamErrorRes),
                                    style = MaterialTheme.typography.bodyMedium,
                                    fontWeight = FontWeight.Medium,
                                    color = MaterialTheme.colorScheme.onErrorContainer,
                                )
                                if (BuildConfig.DEBUG && !uiState.streamErrorDetail.isNullOrBlank()) {
                                    Text(
                                        text = uiState.streamErrorDetail,
                                        style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onErrorContainer,
                                    )
                                }
                            }
                        }
                    }
                }

                val rubric = uiState.rubricBreakdown
                val overall = uiState.overallScore
                if (phase == InterviewPhase.Completed && rubric != null && overall != null) {
                    item(key = "final_rubric_card", contentType = "rubric_summary") {
                        InterviewRubricCard(
                            overallScore = overall,
                            rubric = rubric,
                            summary = uiState.summaryFeedback,
                            onPracticeAgain = onPracticeAgain,
                            onTurnChipClick = onScrollToTurn,
                        )
                    }
                }
            }
        }
    }
}
