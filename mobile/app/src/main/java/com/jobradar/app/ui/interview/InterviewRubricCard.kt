package com.jobradar.app.ui.interview

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.EmojiEvents
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.jobradar.app.R
import com.jobradar.app.domain.model.PillarEvaluationDetail
import com.jobradar.app.domain.model.RubricBreakdown
import com.jobradar.app.domain.model.SummaryFeedback

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun InterviewRubricCard(
    overallScore: Int,
    rubric: RubricBreakdown,
    summary: SummaryFeedback?,
    onPracticeAgain: () -> Unit,
    modifier: Modifier = Modifier,
    onTurnChipClick: (Int) -> Unit = {},
) {
    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
        ),
    ) {
        Column(
            modifier = Modifier.padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.weight(1f),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.EmojiEvents,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(22.dp),
                    )
                    Text(
                        text = stringResource(R.string.interview_rubric_title),
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                    )
                }
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = MaterialTheme.colorScheme.primaryContainer,
                ) {
                    Text(
                        text = stringResource(R.string.match_detail_score_out_of, overallScore),
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                        color = MaterialTheme.colorScheme.onPrimaryContainer,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    )
                }
            }

            val rationales = summary?.pillarRationales
            RubricPillarBar(
                label = stringResource(R.string.interview_rubric_fundamentals),
                score = rubric.fundamentals,
                detail = rationales?.fundamentals,
                onTurnChipClick = onTurnChipClick,
            )
            RubricPillarBar(
                label = stringResource(R.string.interview_rubric_project_depth),
                score = rubric.projectDepth,
                detail = rationales?.projectDepth,
                onTurnChipClick = onTurnChipClick,
            )
            RubricPillarBar(
                label = stringResource(R.string.interview_rubric_communication),
                score = rubric.communication,
                detail = rationales?.communication,
                onTurnChipClick = onTurnChipClick,
            )

            if (summary != null) {
                HorizontalDivider()
                if (summary.citedStrengths.isNotEmpty()) {
                    CitedFeedbackSection(
                        title = stringResource(R.string.interview_rubric_cited_strengths),
                        items = summary.citedStrengths,
                        isStrength = true,
                        onTurnChipClick = onTurnChipClick,
                    )
                } else if (summary.strengths.isNotEmpty()) {
                    RubricBulletGroup(
                        title = stringResource(R.string.interview_rubric_strengths),
                        bullets = summary.strengths,
                    )
                }
                if (summary.citedImprovements.isNotEmpty()) {
                    CitedFeedbackSection(
                        title = stringResource(R.string.interview_rubric_cited_improvements),
                        items = summary.citedImprovements,
                        isStrength = false,
                        onTurnChipClick = onTurnChipClick,
                    )
                } else if (summary.improvements.isNotEmpty()) {
                    RubricBulletGroup(
                        title = stringResource(R.string.interview_rubric_improvements),
                        bullets = summary.improvements,
                    )
                }
                if (summary.recommendedTopics.isNotEmpty()) {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(
                            text = stringResource(R.string.interview_rubric_topics),
                            style = MaterialTheme.typography.labelLarge,
                            fontWeight = FontWeight.SemiBold,
                        )
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            for (topic in summary.recommendedTopics) {
                                Surface(
                                    shape = RoundedCornerShape(10.dp),
                                    color = MaterialTheme.colorScheme.secondaryContainer,
                                ) {
                                    Text(
                                        text = topic,
                                        style = MaterialTheme.typography.labelMedium,
                                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                    )
                                }
                            }
                        }
                    }
                }
            }

            Button(
                onClick = onPracticeAgain,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Icon(
                    imageVector = Icons.Outlined.Refresh,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                )
                Text(
                    text = stringResource(R.string.interview_action_practice_again),
                    modifier = Modifier.padding(start = 8.dp),
                )
            }
        }
    }
}

@Composable
private fun RubricPillarBar(
    label: String,
    score: Int,
    detail: PillarEvaluationDetail? = null,
    onTurnChipClick: (Int) -> Unit = {},
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(text = label, style = MaterialTheme.typography.bodyMedium)
            Text(
                text = stringResource(R.string.match_detail_score_out_of, score),
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
                color = MaterialTheme.colorScheme.primary,
            )
        }
        LinearProgressIndicator(
            progress = { (score.coerceIn(0, 100)) / 100f },
            modifier = Modifier
                .fillMaxWidth()
                .height(8.dp)
                .clip(RoundedCornerShape(4.dp)),
        )
        if (detail != null && detail.hasDetails) {
            RubricPillarRationaleBlock(
                detail = detail,
                onTurnChipClick = onTurnChipClick,
            )
        }
    }
}

@Composable
private fun RubricBulletGroup(
    title: String,
    bullets: List<String>,
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(
            text = title,
            style = MaterialTheme.typography.labelLarge,
            fontWeight = FontWeight.SemiBold,
        )
        for (item in bullets) {
            Text(
                text = "• $item",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}
