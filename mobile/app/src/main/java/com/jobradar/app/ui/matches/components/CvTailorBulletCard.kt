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
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.Verified
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.jobradar.app.R
import com.jobradar.app.domain.model.BulletSection
import com.jobradar.app.domain.model.GroundedBulletRewrite
import com.jobradar.app.domain.model.TailorEvidenceSource

@Composable
fun GroundedBulletDiffCard(
    bullet: GroundedBulletRewrite,
    onCopyText: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    var showEvidence by rememberSaveable { mutableStateOf(false) }

    val sectionLabel = when (bullet.section) {
        BulletSection.EXPERIENCE -> stringResource(R.string.match_detail_tailor_section_experience)
        BulletSection.PROJECT -> stringResource(R.string.match_detail_tailor_section_project)
        BulletSection.SUMMARY -> stringResource(R.string.match_detail_tailor_section_summary)
    }
    val sourceLabel = when (bullet.evidenceSource) {
        TailorEvidenceSource.GITHUB_REPO ->
            stringResource(R.string.match_detail_tailor_source_github)

        TailorEvidenceSource.CV ->
            stringResource(R.string.match_detail_tailor_source_cv)
    }

    Surface(
        shape = RoundedCornerShape(14.dp),
        color = MaterialTheme.colorScheme.surfaceContainer,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f)),
        modifier = modifier.fillMaxWidth(),
    ) {
        Column(
            modifier = Modifier.padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            BulletDiffHeaderRow(
                sectionLabel = sectionLabel,
                sourceLabel = sourceLabel,
                isGithubSource = bullet.evidenceSource == TailorEvidenceSource.GITHUB_REPO,
                groundingVerified = bullet.groundingVerified,
            )

            BulletTextComparisonBlock(
                label = stringResource(R.string.match_detail_tailor_original_label),
                text = bullet.originalText,
                isRewritten = false,
            )
            BulletTextComparisonBlock(
                label = stringResource(R.string.match_detail_tailor_rewritten_label),
                text = bullet.rewrittenText,
                isRewritten = true,
            )

            if (bullet.highlightedKeywords.isNotEmpty()) {
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    bullet.highlightedKeywords.forEach { keyword ->
                        Surface(
                            shape = RoundedCornerShape(6.dp),
                            color = MaterialTheme.colorScheme.tertiaryContainer,
                        ) {
                            Text(
                                text = keyword,
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onTertiaryContainer,
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                            )
                        }
                    }
                }
            }

            if (bullet.hasJdAlignmentDetails) {
                BulletJdAlignmentBlock(bullet = bullet)
            }

            if (showEvidence) {
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = MaterialTheme.colorScheme.surfaceContainerLow,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(10.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Text(
                            text = stringResource(
                                R.string.match_detail_tailor_evidence_ref,
                                bullet.evidenceRef,
                            ),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.primary,
                        )
                        Text(
                            text = "\"${bullet.evidenceExcerpt}\"",
                            style = MaterialTheme.typography.bodySmall,
                            fontStyle = FontStyle.Italic,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TextButton(onClick = { showEvidence = !showEvidence }) {
                    Icon(
                        imageVector = if (showEvidence) {
                            Icons.Outlined.ExpandLess
                        } else {
                            Icons.Outlined.ExpandMore
                        },
                        contentDescription = null,
                        modifier = Modifier.size(16.dp),
                    )
                    Spacer(modifier = Modifier.width(4.dp))
                    Text(
                        text = stringResource(
                            if (showEvidence) {
                                R.string.match_detail_tailor_hide_evidence
                            } else {
                                R.string.match_detail_tailor_show_evidence
                            },
                        ),
                    )
                }
                OutlinedButton(onClick = { onCopyText(bullet.rewrittenText) }) {
                    Icon(
                        imageVector = Icons.Outlined.ContentCopy,
                        contentDescription = null,
                        modifier = Modifier.size(15.dp),
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(text = stringResource(R.string.match_detail_tailor_copy))
                }
            }
        }
    }
}

@Composable
private fun BulletDiffHeaderRow(
    sectionLabel: String,
    sourceLabel: String,
    isGithubSource: Boolean,
    groundingVerified: Boolean,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Surface(
            shape = RoundedCornerShape(8.dp),
            color = MaterialTheme.colorScheme.secondaryContainer,
        ) {
            Text(
                text = sectionLabel,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSecondaryContainer,
                modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
            )
        }
        Surface(
            shape = RoundedCornerShape(8.dp),
            color = if (isGithubSource) {
                MaterialTheme.colorScheme.tertiaryContainer
            } else {
                MaterialTheme.colorScheme.primaryContainer
            },
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (groundingVerified) {
                    Icon(
                        imageVector = Icons.Outlined.Verified,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.tertiary,
                        modifier = Modifier.size(14.dp),
                    )
                    Spacer(modifier = Modifier.width(4.dp))
                }
                Text(
                    text = sourceLabel,
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurface,
                )
            }
        }
    }
}

@Composable
private fun BulletTextComparisonBlock(
    label: String,
    text: String,
    isRewritten: Boolean,
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            fontWeight = if (isRewritten) FontWeight.SemiBold else FontWeight.Normal,
            color = if (isRewritten) {
                MaterialTheme.colorScheme.primary
            } else {
                MaterialTheme.colorScheme.onSurfaceVariant
            },
        )
        Surface(
            shape = RoundedCornerShape(10.dp),
            color = if (isRewritten) {
                MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.55f)
            } else {
                MaterialTheme.colorScheme.surfaceContainerHighest.copy(alpha = 0.65f)
            },
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text(
                text = text,
                style = if (isRewritten) {
                    MaterialTheme.typography.bodyMedium
                } else {
                    MaterialTheme.typography.bodySmall
                },
                color = if (isRewritten) {
                    MaterialTheme.colorScheme.onSurface
                } else {
                    MaterialTheme.colorScheme.onSurfaceVariant
                },
                modifier = Modifier.padding(10.dp),
            )
        }
    }
}
