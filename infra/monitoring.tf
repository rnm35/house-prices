# Watching the live site: metrics made from the app's log lines (one for each search, estimate
# and use of the AI, with timings and nothing about the visitor; see api/HousePrices.Api/Telemetry.cs),
# targets for how often it works and how fast, an email when a target is at risk, and a dashboard.
# Cloud Run's own metrics (requests, response times, cold starts, memory) need nothing set up.

locals {
  events = join(" AND ", [
    "resource.type=\"cloud_run_revision\"",
    "resource.labels.service_name=\"${google_cloud_run_v2_service.app.name}\"",
    "jsonPayload.category=\"HousePrices.Api.Events\"",
  ])
  run = "resource.type=\"cloud_run_revision\" AND resource.label.\"service_name\"=\"${google_cloud_run_v2_service.app.name}\""
  # Milliseconds. 1,000 is a bucket edge, so "within a second" is counted exactly.
  ms_buckets = [25, 50, 100, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 5000, 10000, 20000, 60000]
}

resource "google_logging_metric" "ms" {
  for_each = { search = "search", estimate = "estimate", similar = "similar sales" }
  name     = "house_prices_${each.key}_ms"
  filter   = "${local.events} AND jsonPayload.Event=\"${each.value}\""
  metric_descriptor {
    metric_kind  = "DELTA"
    value_type   = "DISTRIBUTION"
    unit         = "ms"
    display_name = "House prices: ${each.value} time"
  }
  value_extractor = "EXTRACT(jsonPayload.Ms)"
  bucket_options {
    explicit_buckets {
      bounds = local.ms_buckets
    }
  }
}

resource "google_logging_metric" "ai_uses" {
  name   = "house_prices_ai_uses"
  filter = "${local.events} AND jsonPayload.Event=\"ai\""
  metric_descriptor {
    metric_kind  = "DELTA"
    value_type   = "INT64"
    display_name = "House prices: AI uses"
    labels {
      key = "feature"
    }
    labels {
      key = "outcome"
    }
  }
  label_extractors = {
    feature = "EXTRACT(jsonPayload.Feature)"
    outcome = "EXTRACT(jsonPayload.Outcome)"
  }
}

resource "google_logging_metric" "ai_ms" {
  name   = "house_prices_ai_ms"
  filter = "${local.events} AND jsonPayload.Event=\"ai\" AND jsonPayload.Ms>0"
  metric_descriptor {
    metric_kind  = "DELTA"
    value_type   = "DISTRIBUTION"
    unit         = "ms"
    display_name = "House prices: AI time"
    labels {
      key = "feature"
    }
  }
  label_extractors = { feature = "EXTRACT(jsonPayload.Feature)" }
  value_extractor  = "EXTRACT(jsonPayload.Ms)"
  bucket_options {
    explicit_buckets {
      bounds = local.ms_buckets
    }
  }
}

resource "google_logging_metric" "ai_cost" {
  name   = "house_prices_ai_cost"
  filter = "${local.events} AND jsonPayload.Event=\"ai\" AND jsonPayload.CostUsd>0"
  metric_descriptor {
    metric_kind  = "DELTA"
    value_type   = "DISTRIBUTION"
    unit         = "USD"
    display_name = "House prices: AI cost per use"
    labels {
      key = "feature"
    }
  }
  label_extractors = { feature = "EXTRACT(jsonPayload.Feature)" }
  value_extractor  = "EXTRACT(jsonPayload.CostUsd)"
  bucket_options {
    exponential_buckets {
      num_finite_buckets = 24
      growth_factor      = 2
      scale              = 0.000001 # a millionth of a dollar up to about $16
    }
  }
}

# The targets, each measured over the last 28 days.
resource "google_monitoring_custom_service" "app" {
  service_id   = "house-prices"
  display_name = "House prices site"
}

resource "google_monitoring_slo" "works" {
  service             = google_monitoring_custom_service.app.service_id
  slo_id              = "requests-work"
  display_name        = "99.5% of requests don't fail (no 5xx)"
  goal                = 0.995
  rolling_period_days = 28
  request_based_sli {
    good_total_ratio {
      total_service_filter = "metric.type=\"run.googleapis.com/request_count\" AND ${local.run}"
      bad_service_filter   = "metric.type=\"run.googleapis.com/request_count\" AND ${local.run} AND metric.label.\"response_code_class\"=\"5xx\""
    }
  }
}

resource "google_monitoring_slo" "fast" {
  for_each            = { search = "address searches", estimate = "estimates" }
  service             = google_monitoring_custom_service.app.service_id
  slo_id              = "${each.key}-within-a-second"
  display_name        = "95% of ${each.value} answered within a second"
  goal                = 0.95
  rolling_period_days = 28
  request_based_sli {
    distribution_cut {
      distribution_filter = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.ms[each.key].name}\" AND resource.type=\"cloud_run_revision\""
      range {
        max = 1000
      }
    }
  }
}

# An email when a target has used three-quarters of its allowance for failures or slow answers
# (its error budget) in the last 28 days. With a handful of visits a day, alerts on how fast the
# budget is being used would go off at a single slow request, so this asks how much is left.
resource "google_monitoring_alert_policy" "target" {
  for_each = merge(
    { works = google_monitoring_slo.works },
    { for k, v in google_monitoring_slo.fast : k => v },
  )
  display_name = "house-prices: \"${each.value.display_name}\" is at risk"
  combiner     = "OR"
  conditions {
    display_name = "Under a quarter of the error budget left"
    condition_threshold {
      filter          = "select_slo_budget_fraction(\"${each.value.name}\")"
      comparison      = "COMPARISON_LT"
      threshold_value = 0.25
      duration        = "0s"
    }
  }
  alert_strategy {
    auto_close = "604800s"
  }
  documentation {
    content = "See the House prices dashboard and the service's targets in Cloud Monitoring. Timings are in the app's logs (jsonPayload.Event)."
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
}

resource "google_monitoring_dashboard" "app" {
  dashboard_json = jsonencode({
    displayName = "House prices"
    mosaicLayout = {
      columns = 12
      tiles = [
        for i, w in [
          {
            title = "Requests a minute, by result"
            xyChart = { dataSets = [{
              plotType = "STACKED_BAR"
              timeSeriesQuery = { timeSeriesFilter = {
                filter      = "metric.type=\"run.googleapis.com/request_count\" AND ${local.run}"
                aggregation = { alignmentPeriod = "60s", perSeriesAligner = "ALIGN_RATE", crossSeriesReducer = "REDUCE_SUM", groupByFields = ["metric.label.\"response_code_class\""] }
              } }
            }] }
          },
          {
            title = "Response time, every request (median and 95th percentile)"
            xyChart = { dataSets = [for p in ["50", "95"] : {
              plotType = "LINE"
              timeSeriesQuery = { timeSeriesFilter = {
                filter      = "metric.type=\"run.googleapis.com/request_latencies\" AND ${local.run}"
                aggregation = { alignmentPeriod = "300s", perSeriesAligner = "ALIGN_DELTA", crossSeriesReducer = "REDUCE_PERCENTILE_${p}" }
              } }
            }] }
          },
          {
            title = "Search, estimate and similar sales time, 95th percentile (target: within 1,000 ms)"
            xyChart = { dataSets = [for k, m in google_logging_metric.ms : {
              plotType       = "LINE"
              legendTemplate = k
              timeSeriesQuery = { timeSeriesFilter = {
                filter      = "metric.type=\"logging.googleapis.com/user/${m.name}\" AND resource.type=\"cloud_run_revision\""
                aggregation = { alignmentPeriod = "300s", perSeriesAligner = "ALIGN_DELTA", crossSeriesReducer = "REDUCE_PERCENTILE_95" }
              } }
            }] }
          },
          {
            title = "Cold starts: time to start a copy of the app (95th percentile)"
            xyChart = { dataSets = [{
              plotType = "LINE"
              timeSeriesQuery = { timeSeriesFilter = {
                filter      = "metric.type=\"run.googleapis.com/container/startup_latencies\" AND ${local.run}"
                aggregation = { alignmentPeriod = "300s", perSeriesAligner = "ALIGN_DELTA", crossSeriesReducer = "REDUCE_PERCENTILE_95" }
              } }
            }] }
          },
          {
            title = "Copies of the app running"
            xyChart = { dataSets = [{
              plotType = "LINE"
              timeSeriesQuery = { timeSeriesFilter = {
                filter      = "metric.type=\"run.googleapis.com/container/instance_count\" AND ${local.run}"
                aggregation = { alignmentPeriod = "60s", perSeriesAligner = "ALIGN_MAX", crossSeriesReducer = "REDUCE_SUM" }
              } }
            }] }
          },
          {
            title = "Memory used, of 1 GiB (99th percentile)"
            xyChart = { dataSets = [{
              plotType = "LINE"
              timeSeriesQuery = { timeSeriesFilter = {
                filter      = "metric.type=\"run.googleapis.com/container/memory/utilizations\" AND ${local.run}"
                aggregation = { alignmentPeriod = "300s", perSeriesAligner = "ALIGN_DELTA", crossSeriesReducer = "REDUCE_PERCENTILE_99" }
              } }
            }] }
          },
          {
            title = "AI uses an hour, by result"
            xyChart = { dataSets = [{
              plotType = "STACKED_BAR"
              timeSeriesQuery = { timeSeriesFilter = {
                filter      = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.ai_uses.name}\" AND resource.type=\"cloud_run_revision\""
                aggregation = { alignmentPeriod = "3600s", perSeriesAligner = "ALIGN_DELTA", crossSeriesReducer = "REDUCE_SUM", groupByFields = ["metric.label.\"outcome\""] }
              } }
            }] }
          },
          {
            title = "AI: time per use (95th percentile, ms) and cost per use (median, dollars)"
            xyChart = { dataSets = [
              {
                plotType       = "LINE"
                legendTemplate = "time"
                timeSeriesQuery = { timeSeriesFilter = {
                  filter      = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.ai_ms.name}\" AND resource.type=\"cloud_run_revision\""
                  aggregation = { alignmentPeriod = "3600s", perSeriesAligner = "ALIGN_DELTA", crossSeriesReducer = "REDUCE_PERCENTILE_95" }
                } }
              },
              {
                plotType       = "LINE"
                legendTemplate = "cost"
                targetAxis     = "Y2"
                timeSeriesQuery = { timeSeriesFilter = {
                  filter      = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.ai_cost.name}\" AND resource.type=\"cloud_run_revision\""
                  aggregation = { alignmentPeriod = "3600s", perSeriesAligner = "ALIGN_DELTA", crossSeriesReducer = "REDUCE_PERCENTILE_50" }
                } }
              },
            ] }
          },
          {
            title = "Database CPU"
            xyChart = { dataSets = [{
              plotType = "LINE"
              timeSeriesQuery = { timeSeriesFilter = {
                filter      = "metric.type=\"cloudsql.googleapis.com/database/cpu/utilization\" AND resource.type=\"cloudsql_database\""
                aggregation = { alignmentPeriod = "300s", perSeriesAligner = "ALIGN_MEAN" }
              } }
            }] }
          },
        ] : { xPos = (i % 3) * 4, yPos = floor(i / 3) * 4, width = 4, height = 4, widget = w }
      ]
    }
  })
}

output "dashboard" {
  value = "https://console.cloud.google.com/monitoring/dashboards/builder/${element(split("/", google_monitoring_dashboard.app.id), 3)}?project=${var.project_id}"
}
