variable "gcp_project_id" {
  type        = string
  description = "Google Cloud project ID for PodThai Studio deployment"
}

variable "region" {
  type        = string
  default     = "asia-southeast1"
  description = "GCP region (Singapore for lowest latency to Thailand)"
}

variable "api_image" {
  type        = string
  default     = "ghcr.io/realricetk/podthai-studio-api:latest"
  description = "Container image URI for FastAPI backend"
}

variable "frontend_image" {
  type        = string
  default     = "ghcr.io/realricetk/podthai-studio-frontend:latest"
  description = "Container image URI for React/Nginx frontend"
}

variable "queue_backend" {
  type        = string
  default     = "local"
  description = "Queue mode: local (single-instance Cloud Run) or redis (with Memorystore/Upstash)"
}

variable "tts_engine" {
  type        = string
  default     = "edge"
  description = "Default TTS engine in cloud runtime (edge or voicestudio via remote GPU worker)"
}

variable "cors_origins" {
  type        = string
  default     = "https://podthai.example.com"
  description = "Comma-separated allowed CORS origins"
}
