package com.jobradar.app.data.remote

import com.jobradar.app.core.network.ApiResponse
import com.jobradar.app.data.remote.dto.AnalysisJobDto
import com.jobradar.app.data.remote.dto.CandidateProfileDto
import com.jobradar.app.data.remote.dto.CandidateProfileUpdateRequestDto
import com.jobradar.app.data.remote.dto.CreateInterviewSessionRequestDto
import com.jobradar.app.data.remote.dto.HealthDto
import com.jobradar.app.data.remote.dto.InterviewSessionDto
import com.jobradar.app.data.remote.dto.MatchResultDto
import com.jobradar.app.data.remote.dto.TailorCvRequestDto
import com.jobradar.app.data.remote.dto.TailorCvResponseDto
import okhttp3.MultipartBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.Multipart
import retrofit2.http.POST
import retrofit2.http.PUT
import retrofit2.http.Part
import retrofit2.http.Path
import retrofit2.http.Query

/**
 * Retrofit contract for JobRadar backend v1 endpoints.
 */
interface JobRadarApiService {
    @GET("health")
    suspend fun getHealth(): Response<ApiResponse<HealthDto>>

    @Multipart
    @POST("cv/analyze")
    suspend fun analyzeCv(
        @Part cvFile: MultipartBody.Part,
        @Part linkedinPdf: MultipartBody.Part? = null,
    ): Response<ApiResponse<AnalysisJobDto>>

    @GET("jobs/{job_id}")
    suspend fun getAnalysisJob(
        @Path("job_id") jobId: String,
    ): Response<ApiResponse<AnalysisJobDto>>

    @GET("profiles/me")
    suspend fun getMyProfile(): Response<ApiResponse<CandidateProfileDto>>

    @PUT("profiles/me")
    suspend fun updateMyProfile(
        @Body request: CandidateProfileUpdateRequestDto,
    ): Response<ApiResponse<CandidateProfileDto>>

    @POST("matches/rerun")
    suspend fun rerunMatches(): Response<ApiResponse<AnalysisJobDto>>

    @GET("matches")
    suspend fun getMatches(
        @Query("job_id") jobId: String,
    ): Response<ApiResponse<List<MatchResultDto>>>

    @POST("matches/{match_id}/tailor-cv")
    suspend fun tailorCvForMatch(
        @Path("match_id") matchId: String,
        @Body request: TailorCvRequestDto = TailorCvRequestDto(),
    ): Response<ApiResponse<TailorCvResponseDto>>

    @POST("interviews/sessions")
    suspend fun createInterviewSession(
        @Body request: CreateInterviewSessionRequestDto,
    ): Response<ApiResponse<InterviewSessionDto>>

    @GET("interviews/sessions/{session_id}")
    suspend fun getInterviewSession(
        @Path("session_id") sessionId: String,
    ): Response<ApiResponse<InterviewSessionDto>>
}
