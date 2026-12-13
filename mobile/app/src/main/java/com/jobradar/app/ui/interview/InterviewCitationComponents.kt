package com.jobradar.app.ui.interview

import androidx.annotation.StringRes
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.outlined.CheckCircleOutline
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.jobradar.app.R
import com.jobradar.app.domain.model.CitedFeedbackItem
import com.jobradar.app.domain.model.PillarEvaluationDetail
import com.jobradar.app.domain.model.TurnFeedback

@Composable
fun TurnFeedbackDetailRows(
    feedback: TurnFeedback,
    tintColor: Color,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        feedback.demonstratedProof?.takeIf { it.isNotBlank() }?.let { proof ->
            FeedbackDetailRow(
                icon = Icons.Outlined.CheckCircleOutline,
                labelRes = R.string.interview_feedback_demonstrated_label,
                body = proof,
                tintColor = tintColor,
            )
        }
        feedback.missingMechanics?.takeIf { it.isNotBlank() }?.let { missing ->
            FeedbackDetailRow(
                icon = Icons.Outlined.Info,
                labelRes = R.string.interview_feedback_missing_label,
                body = missing,
                tintColor = tintColor,
            )
        }
        feedback.referenceAnchor?.takeIf { it.isNotBlank() }?.let { anchor ->
            FeedbackDetailRow(
                icon = Icons.Outlined.BookmarkBorder,
                labelRes = R.string.interview_feedback_anchor_label,
                body = anchor,
                tintColor = tintColor,
            )
        }
    }
}

@Composable
private fun FeedbackDetailRow(
    icon: ImageVector,
    @StringRes labelRes: Int,
    body: String,
    tintColor: Color,
) {
    Row(
        horizontalArrangement = Arrangement.spacedBy(5.dp),
        verticalAlignment = Alignment.Top,
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            tint = tintColor,
            modifier = Modifier
                .padding(top = 2.dp)
                .size(13.dp),
        )
        Text(
            text = "${stringResource(labelRes)}: $body",
            style = MaterialTheme.typography.bodySmall,
            color = tintColor,
        )
    }
}

@Composable
fun RubricPillarRationaleBlock(
    detail: PillarEvaluationDetail,
    onTurnChipClick: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    var showQuotes by rememberSaveable { mutableStateOf(false) }

    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(top = 4.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        if (detail.rationale.isNotBlank()) {
            Text(
                text = detail.rationale,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (detail.citedTurns.isNotEmpty()) {
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                detail.citedTurns.forEach { turnNo ->
                    TurnCitationChip(
                        turnNumber = turnNo,
                        onClick = { onTurnChipClick(turnNo) },
                    )
                }
            }
        }
        if (detail.turnQuotes.isNotEmpty()) {
            TextButton(onClick = { showQuotes = !showQuotes }) {
                Icon(
                    imageVector = if (showQuotes) {
                        Icons.Outlined.ExpandLess
                    } else {
                        Icons.Outlined.ExpandMore
                    },
                    contentDescription = null,
                    modifier = Modifier.size(15.dp),
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text(
                    text = if (showQuotes) {
                        stringResource(R.string.interview_rubric_hide_quotes)
                    } else {
                        stringResource(R.string.interview_rubric_show_quotes, detail.turnQuotes.size)
                    },
                    style = MaterialTheme.typography.labelSmall,
                )
            }
            if (showQuotes) {
                Surface(
                    shape = RoundedCornerShape(10.dp),
                    color = MaterialTheme.colorScheme.surfaceContainer,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f)),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(10.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        detail.turnQuotes.forEach { quote ->
                            Text(
                                text = "• $quote",
                                style = MaterialTheme.typography.bodySmall,
                                fontStyle = FontStyle.Italic,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun CitedFeedbackSection(
    title: String,
    items: List<CitedFeedbackItem>,
    isStrength: Boolean,
    onTurnChipClick: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.labelLarge,
            fontWeight = FontWeight.SemiBold,
        )
        items.forEach { item ->
            Surface(
                shape = RoundedCornerShape(12.dp),
                color = MaterialTheme.colorScheme.surfaceContainer,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f)),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    if (item.citedTurns.isNotEmpty() || item.targetContext.isNotBlank()) {
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            item.citedTurns.forEach { turnNo ->
                                TurnCitationChip(
                                    turnNumber = turnNo,
                                    onClick = { onTurnChipClick(turnNo) },
                                )
                            }
                            if (item.targetContext.isNotBlank()) {
                                Surface(
                                    shape = RoundedCornerShape(8.dp),
                                    color = if (isStrength) {
                                        MaterialTheme.colorScheme.tertiaryContainer
                                    } else {
                                        MaterialTheme.colorScheme.secondaryContainer
                                    },
                                ) {
                                    Text(
                                        text = stringResource(
                                            R.string.interview_rubric_context_prefix,
                                            item.targetContext,
                                        ),
                                        style = MaterialTheme.typography.labelSmall,
                                        color = if (isStrength) {
                                            MaterialTheme.colorScheme.onTertiaryContainer
                                        } else {
                                            MaterialTheme.colorScheme.onSecondaryContainer
                                        },
                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                                    )
                                }
                            }
                        }
                    }
                    Text(
                        text = item.claim,
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium,
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                    if (item.evidence.isNotBlank()) {
                        Text(
                            text = item.evidence,
                            style = MaterialTheme.typography.bodySmall,
                            fontStyle = FontStyle.Italic,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun TurnCitationChip(
    turnNumber: Int,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val cd = stringResource(R.string.interview_rubric_turn_chip_cd, turnNumber)
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(8.dp),
        color = MaterialTheme.colorScheme.primaryContainer,
        modifier = modifier.semantics { contentDescription = cd },
    ) {
        Text(
            text = stringResource(R.string.interview_turn_badge, turnNumber),
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.SemiBold,
            color = MaterialTheme.colorScheme.onPrimaryContainer,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
        )
    }
}
