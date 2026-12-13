package com.jobradar.app.ui.matches.components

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
import androidx.compose.material.icons.outlined.AddCircleOutline
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.CheckCircleOutline
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.jobradar.app.R
import com.jobradar.app.domain.model.SkillAssessment
import com.jobradar.app.domain.model.SkillMatchStatus
import com.jobradar.app.domain.usecase.WhatIfScoreProjection
import java.util.Locale

@Composable
fun WhatIfSimulatorCard(
    matchedSkills: List<String>,
    missingSkills: List<String>,
    simulatedLearnedSkills: Set<String>,
    projection: WhatIfScoreProjection,
    onToggleMissingSkill: (String) -> Unit,
    onResetSimulation: () -> Unit,
    modifier: Modifier = Modifier,
    skillAssessments: List<SkillAssessment> = emptyList(),
    onInspectSkill: (String) -> Unit = {},
) {
    val selectedKeys = simulatedLearnedSkills.map { it.trim().lowercase(Locale.ROOT) }.toSet()
    val assessmentKeys = skillAssessments.map { it.skillName.trim().lowercase(Locale.ROOT) }.toSet()
    val firstMissingAssessment = skillAssessments.firstOrNull { it.status == SkillMatchStatus.MISSING }

    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
        ),
    ) {
        Column(
            modifier = Modifier.padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(
                text = stringResource(R.string.match_detail_section_skill_gap),
                style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.onSurface,
            )

            MatchedSkillsGroup(
                matchedSkills = matchedSkills,
                assessmentKeys = assessmentKeys,
                onInspectSkill = onInspectSkill,
            )

            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = stringResource(R.string.match_detail_missing_skills),
                        style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.secondary,
                    )
                    firstMissingAssessment?.let { target ->
                        TextButton(onClick = { onInspectSkill(target.skillName) }) {
                            Icon(
                                imageVector = Icons.Outlined.Info,
                                contentDescription = null,
                                modifier = Modifier.size(15.dp),
                            )
                            Spacer(modifier = Modifier.width(4.dp))
                            Text(text = stringResource(R.string.match_detail_skill_evidence_action))
                        }
                    }
                }
                if (missingSkills.isEmpty()) {
                    Text(
                        text = stringResource(R.string.match_detail_no_missing_skills),
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.tertiary,
                    )
                } else {
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        missingSkills.forEach { skill ->
                            val isSelected = skill.trim().lowercase(Locale.ROOT) in selectedKeys
                            FilterChip(
                                selected = isSelected,
                                onClick = { onToggleMissingSkill(skill) },
                                label = { Text(text = skill) },
                                leadingIcon = {
                                    Icon(
                                        imageVector = if (isSelected) {
                                            Icons.Outlined.CheckCircle
                                        } else {
                                            Icons.Outlined.AddCircleOutline
                                        },
                                        contentDescription = null,
                                        modifier = Modifier.size(16.dp),
                                    )
                                },
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = MaterialTheme.colorScheme.tertiaryContainer,
                                    selectedLabelColor = MaterialTheme.colorScheme.onTertiaryContainer,
                                    selectedLeadingIconColor = MaterialTheme.colorScheme.tertiary,
                                ),
                            )
                        }
                    }
                    WhatIfProjectionBanner(
                        projection = projection,
                        onResetSimulation = onResetSimulation,
                    )
                }
            }
        }
    }
}

@Composable
private fun MatchedSkillsGroup(
    matchedSkills: List<String>,
    assessmentKeys: Set<String>,
    onInspectSkill: (String) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(
            text = stringResource(R.string.match_detail_matched_skills),
            style = MaterialTheme.typography.labelLarge,
            color = MaterialTheme.colorScheme.tertiary,
        )
        if (matchedSkills.isEmpty()) {
            Text(
                text = stringResource(R.string.match_detail_no_matched_skills),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        } else {
            val hasAnyAssessment = matchedSkills.any {
                it.trim().lowercase(Locale.ROOT) in assessmentKeys
            }
            if (hasAnyAssessment) {
                Text(
                    text = stringResource(R.string.match_detail_matched_tap_hint),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                matchedSkills.forEach { skill ->
                    val canInspect = skill.trim().lowercase(Locale.ROOT) in assessmentKeys
                    Surface(
                        onClick = { if (canInspect) onInspectSkill(skill) },
                        enabled = canInspect,
                        shape = RoundedCornerShape(10.dp),
                        color = MaterialTheme.colorScheme.tertiaryContainer,
                        border = BorderStroke(
                            1.dp,
                            MaterialTheme.colorScheme.tertiary.copy(alpha = 0.35f),
                        ),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.CheckCircleOutline,
                                contentDescription = null,
                                tint = MaterialTheme.colorScheme.tertiary,
                                modifier = Modifier.size(16.dp),
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                text = skill,
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onTertiaryContainer,
                            )
                            if (canInspect) {
                                Spacer(modifier = Modifier.width(5.dp))
                                Icon(
                                    imageVector = Icons.Outlined.Info,
                                    contentDescription = null,
                                    tint = MaterialTheme.colorScheme.tertiary,
                                    modifier = Modifier.size(14.dp),
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun WhatIfProjectionBanner(
    projection: WhatIfScoreProjection,
    onResetSimulation: () -> Unit,
) {
    Surface(
        shape = RoundedCornerShape(12.dp),
        color = if (projection.isSimulating) {
            MaterialTheme.colorScheme.tertiaryContainer.copy(alpha = 0.7f)
        } else {
            MaterialTheme.colorScheme.surfaceContainer
        },
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                imageVector = Icons.Outlined.Tune,
                contentDescription = null,
                tint = if (projection.isSimulating) {
                    MaterialTheme.colorScheme.tertiary
                } else {
                    MaterialTheme.colorScheme.primary
                },
                modifier = Modifier.size(18.dp),
            )
            Spacer(modifier = Modifier.width(10.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = stringResource(R.string.match_detail_whatif_banner_title),
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.SemiBold,
                    color = MaterialTheme.colorScheme.onSurface,
                )
                val bodyText = if (projection.isSimulating) {
                    stringResource(
                        R.string.match_detail_whatif_selected_summary,
                        projection.selectedMissingCount,
                        projection.totalMissingCount,
                        projection.originalMatchScore,
                        projection.projectedMatchScore,
                    )
                } else {
                    stringResource(R.string.match_detail_whatif_hint)
                }
                Text(
                    text = bodyText,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            if (projection.isSimulating) {
                TextButton(onClick = onResetSimulation) {
                    Text(text = stringResource(R.string.match_detail_whatif_reset))
                }
            }
        }
    }
}
