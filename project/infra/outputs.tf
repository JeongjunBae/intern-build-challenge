output "public_ip" {
  description = "Stable public IPv4 address of the demo instance."
  value       = aws_lightsail_static_ip_attachment.app.ip_address
}

output "app_url" {
  description = "Public URL after running the application deployment script."
  value       = "https://${coalesce(var.app_domain, aws_lightsail_static_ip_attachment.app.ip_address)}"
}

output "ssh_user" {
  description = "Default login on the Ubuntu instance."
  value       = "ubuntu"
}
