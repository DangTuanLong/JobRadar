package com.jobradar.app.ui.matches.detail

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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.CompareArrows
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Verified
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.jobradar.app.R
import com.jobradar.app.domain.model.CandidateSourceType
import com.jobradar.app.domain.model.CompanySourceType
import com.jobradar.app.domain.model.SkillAssessment
import com.jobradar.app.domain.model.SkillMatchStatus

@Composable
fun TwoWaySkillPreviewCard(
    assessments: List<SkillAssessment>,
    onInspectSkill: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val featured = assessments.firstOrNull { it.status == SkillMatchStatus.MATCHED }
        ?: assessments.firstOrNull() ?: return

    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = stringResource(R.string.match_detail_twoway_preview_title),
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.weight(1f),
                )
                TextButton(onClick = { onInspectSkill(featured.skillName) }) {
                    Text(text = stringResource(R.string.match_detail_twoway_view_detail))
                }
            }
            Surface(
                onClick = { onInspectSkill(featured.skillName) },
                shape = RoundedCornerShape(12.dp),
                color = MaterialTheme.colorScheme.surfaceContainer,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f)),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = featured.skillName,
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.primary,
                    )
                    CandidateEvidenceBox(assessment = featured, showUrl = false, onOpenUrl = {})
                    CompanyEvidenceBox(assessment = featured, showUrl = false, onOpenUrl = {})
                }
            }
            if (assessments.size > 1) {
                Text(
                    text = stringResource(R.string.match_detail_twoway_other_skills),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    assessments.forEach { item ->
                        val isMatched = item.status == SkillMatchStatus.MATCHED
                        Surface(
                            onClick = { onInspectSkill(item.skillName) },
                            shape = RoundedCornerShape(10.dp),
                            color = if (isMatched) {
                                MaterialTheme.colorScheme.tertiaryContainer
                            } else {
                                MaterialTheme.colorScheme.secondaryContainer
                            },
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = item.skillName,
                                    style = MaterialTheme.typography.labelMedium,
                                    color = if (isMatched) {
                                        MaterialTheme.colorScheme.onTertiaryContainer
                                    } else {
                                        MaterialTheme.colorScheme.onSecondaryContainer
                                    },
                                )
                                Spacer(modifier = Modifier.width(5.dp))
                                Icon(Icons.Outlined.Info, contentDescription = null, modifier = Modifier.size(14.dp))
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TwoWaySkillEvidenceSheet(
    assessment: SkillAssessment,
    onOpenUrl: (String) -> Unit,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val isMatched = assessment.status == SkillMatchStatus.MATCHED

    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheetState, modifier = modifier) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(
                text = assessment.skillName,
                style = MaterialTheme.typography.headlineSmall,
                color = MaterialTheme.colorScheme.onSurface,
            )
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = if (isMatched) MaterialTheme.colorScheme.tertiaryContainer else MaterialTheme.colorScheme.secondaryContainer,
                ) {
                    Text(
                        text = stringResource(if (isMatched) R.string.match_detail_twoway_status_matched else R.string.match_detail_twoway_status_missing),
                        style = MaterialTheme.typography.labelMedium,
                        color = if (isMatched) MaterialTheme.colorScheme.onTertiaryContainer else MaterialTheme.colorScheme.onSecondaryContainer,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                    )
                }
                if (assessment.groundingVerified) {
                    Surface(shape = RoundedCornerShape(8.dp), color = MaterialTheme.colorScheme.primaryContainer) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Outlined.Verified, contentDescription = null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(14.dp))
                            Spacer(modifier = Modifier.width(4.dp))
                            Text(
                                text = stringResource(R.string.match_detail_twoway_verified_badge),
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onPrimaryContainer,
                            )
                        }
                    }
                }
            }
            CandidateEvidenceBox(assessment = assessment, showUrl = true, onOpenUrl = onOpenUrl)
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Center) {
                Icon(Icons.Outlined.CompareArrows, contentDescription = null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(22.dp))
            }
            CompanyEvidenceBox(assessment = assessment, showUrl = true, onOpenUrl = onOpenUrl)
            if (assessment.fitRationale.isNotBlank()) {
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = MaterialTheme.colorScheme.surfaceContainerLow,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(
                            text = stringResource(R.string.match_detail_twoway_rationale_block),
                            style = MaterialTheme.typography.titleSmall,
                            color = MaterialTheme.colorScheme.primary,
                        )
                        Text(text = assessment.fitRationale, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurface)
                    }
                }
            }
            OutlinedButton(onClick = onDismiss, modifier = Modifier.fillMaxWidth()) {
                Text(text = stringResource(R.string.profile_provenance_close))
            }
        }
    }
}

@Composable
private fun CandidateEvidenceBox(assessment: SkillAssessment, showUrl: Boolean, onOpenUrl: (String) -> Unit) {
    val hasProof = assessment.candidateSourceType != CandidateSourceType.NONE
    val c = MaterialTheme.colorScheme
    EvidenceBlockBox(
        title = stringResource(R.string.match_detail_twoway_candidate_block),
        sourceBadge = stringResource(candidateSourceLabelRes(assessment.candidateSourceType)),
        sourceLabel = assessment.candidateSourceLabel,
        proofText = assessment.candidateProof.ifBlank { stringResource(R.string.match_detail_twoway_candidate_empty) },
        containerColor = if (hasProof) c.tertiaryContainer.copy(alpha = 0.4f) else c.surfaceContainerHigh,
        badgeColor = if (hasProof) c.tertiaryContainer else c.secondaryContainer,
        badgeContentColor = if (hasProof) c.onTertiaryContainer else c.onSecondaryContainer,
        safeUrl = if (showUrl && assessment.hasSafeCandidateUrl) assessment.candidateSourceUrl else null,
        onOpenUrl = onOpenUrl,
    )
}
@Composable
private fun CompanyEvidenceBox(assessment: SkillAssessment, showUrl: Boolean, onOpenUrl: (String) -> Unit) =
    EvidenceBlockBox(
        title = stringResource(R.string.match_detail_twoway_company_block),
        sourceBadge = stringResource(companySourceLabelRes(assessment.companySourceType)),
        sourceLabel = assessment.companySourceLabel,
        proofText = assessment.companyRequirementProof.ifBlank { stringResource(R.string.match_detail_twoway_company_empty) },
        containerColor = MaterialTheme.colorScheme.secondaryContainer.copy(alpha = 0.4f),
        badgeColor = MaterialTheme.colorScheme.secondaryContainer,
        badgeContentColor = MaterialTheme.colorScheme.onSecondaryContainer,
        safeUrl = if (showUrl && assessment.hasSafeCompanyUrl) assessment.companySourceUrl else null,
        onOpenUrl = onOpenUrl,
    )

@Composable
private fun EvidenceBlockBox(
    title: String, sourceBadge: String, sourceLabel: String, proofText: String,
    containerColor: Color, badgeColor: Color, badgeContentColor: Color,
    safeUrl: String?, onOpenUrl: (String) -> Unit,
) {
    Surface(shape = RoundedCornerShape(12.dp), color = containerColor, modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text(text = title, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.onSurface)
                Surface(shape = RoundedCornerShape(6.dp), color = badgeColor) {
                    Text(text = sourceBadge, style = MaterialTheme.typography.labelSmall, color = badgeContentColor, modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp))
                }
            }
            if (sourceLabel.isNotBlank()) {
                Text(text = sourceLabel, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
            }
            Text(text = proofText, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurface)
            safeUrl?.let { url ->
                TextButton(onClick = { onOpenUrl(url) }, modifier = Modifier.align(Alignment.End)) {
                    Text(text = stringResource(R.string.match_detail_twoway_open_source))
                    Spacer(modifier = Modifier.width(4.dp))
                    Icon(Icons.AutoMirrored.Outlined.OpenInNew, contentDescription = null, modifier = Modifier.size(14.dp))
                }
            }
        }
    }
}

@StringRes
private fun candidateSourceLabelRes(type: CandidateSourceType): Int = when (type) {
    CandidateSourceType.CV -> R.string.evidence_source_cv
    CandidateSourceType.GITHUB -> R.string.evidence_source_github
    CandidateSourceType.PORTFOLIO -> R.string.evidence_source_portfolio
    CandidateSourceType.LINKEDIN_PDF -> R.string.evidence_source_linkedin
    CandidateSourceType.NONE -> R.string.evidence_source_none
}

@StringRes
private fun companySourceLabelRes(type: CompanySourceType): Int = when (type) {
    CompanySourceType.JD_REQUIRED -> R.string.company_source_jd_required
    CompanySourceType.JD_NICE_TO_HAVE -> R.string.company_source_jd_nice
    CompanySourceType.JD_DESCRIPTION -> R.string.company_source_jd_desc
    CompanySourceType.COMPANY_TECH_STACK -> R.string.company_source_tech_stack
    CompanySourceType.WEB_EVIDENCE -> R.string.company_source_web
}
