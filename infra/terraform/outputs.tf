output "api_url" {
  description = "Deployed FastAPI Cloud Run HTTPS URL"
  value       = google_cloud_run_v2_service.podthai_api.uri
}

output "frontend_url" {
  description = "Deployed Web Studio Cloud Run HTTPS URL"
  value       = google_cloud_run_v2_service.podthai_frontend.uri
}

output "audio_bucket_name" {
  description = "Object Storage bucket for generated podcast MP3 episodes"
  value       = google_storage_bucket.podcast_audio.name
}
