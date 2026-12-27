terraform {
  required_version = ">= 1.7.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.gcp_project_id
  region  = var.region
}

resource "google_storage_bucket" "podcast_audio" {
  name                        = "${var.gcp_project_id}-podthai-audio"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = false

  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age = 90
    }
  }
}

resource "google_cloud_run_v2_service" "podthai_api" {
  name     = "podthai-studio-api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    # Jobs run inside the API process and SQLite lives in the container: exactly one instance, never paused.
    # A new revision or a restart still loses the episode list until DATABASE_URL points at a PostgreSQL server.
    scaling {
      min_instance_count = 1
      max_instance_count = 1
    }

    containers {
      image = var.api_image
      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = "2"
          memory = "2Gi"
        }
        cpu_idle = false
      }

      env {
        name  = "APP_ENV"
        value = "production"
      }
      env {
        name  = "APP_PASSWORD"
        value = var.app_password
      }
      env {
        name  = "QUEUE_BACKEND"
        value = var.queue_backend
      }
      env {
        name  = "TTS_ENGINE"
        value = var.tts_engine
      }
      env {
        name  = "STORAGE_BACKEND"
        value = "s3"
      }
      env {
        name  = "S3_BUCKET"
        value = google_storage_bucket.podcast_audio.name
      }
      env {
        name  = "S3_ENDPOINT_URL"
        value = "https://storage.googleapis.com"
      }
      env {
        name  = "CORS_ORIGINS"
        value = var.cors_origins
      }

      startup_probe {
        http_get {
          path = "/health"
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service" "podthai_frontend" {
  name     = "podthai-studio-web"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.frontend_image
      ports {
        container_port = 80
      }
    }
  }
}
