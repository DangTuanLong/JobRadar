package com.jobradar.app.ui.matches.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.jobradar.app.R
import com.jobradar.app.ui.matches.detail.CvTailorUiState

@Composable
fun CvTailorDiffSection(
    tailorState: CvTailorUiState,
    onRequestTailor: () -> Unit,
    onRefreshTailor: () -> Unit,
    onCopyText: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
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
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    imageVector = Icons.Outlined.AutoAwesome,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(20.dp),
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    text = stringResource(R.string.match_detail_tailor_section_title),
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                )
            }
            Text(
                text = stringResource(R.string.match_detail_tailor_section_desc),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            when (tailorState) {
                CvTailorUiState.Idle -> {
                    Button(
                        onClick = onRequestTailor,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.AutoAwesome,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(text = stringResource(R.string.match_detail_tailor_cta))
                    }
                }

                CvTailorUiState.Loading -> CvTailorLoadingCard()

                is CvTailorUiState.Error -> CvTailorErrorCard(
                    messageRes = tailorState.messageRes,
                    detailMessage = tailorState.detailMessage,
                    onRetry = onRequestTailor,
                )

                is CvTailorUiState.Success -> {
                    val suggestion = tailorState.suggestion
                    if (suggestion.rewrittenBullets.isEmpty()) {
                        Text(
                            text = stringResource(R.string.match_detail_tailor_empty_bullets),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    } else {
                        suggestion.rewrittenBullets.forEach { bullet ->
                            GroundedBulletDiffCard(
                                bullet = bullet,
                                onCopyText = onCopyText,
                            )
                        }
                    }

                    if (suggestion.projectRecommendations.isNotEmpty()) {
                        ProjectUpgradeRecommendationsCard(
                            recommendations = suggestion.projectRecommendations,
                        )
                    }

                    OutlinedButton(
                        onClick = onRefreshTailor,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(text = stringResource(R.string.match_detail_tailor_refresh))
                    }
                }
            }
        }
    }
}
