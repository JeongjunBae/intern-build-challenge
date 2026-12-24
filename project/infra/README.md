# AWS deployment

The Terraform configuration creates an Ubuntu 24.04 Lightsail instance (`small_3_0`, 2 GB RAM), a static public IPv4 address, an imported RSA SSH key and firewall rules for HTTP, HTTPS and the deployer's SSH CIDR. The launch script installs Docker and Compose. PostgreSQL is available only on the internal container network and stores its data on a named volume on the instance's persistent disk.

The AWS 2 GB Linux bundle with public IPv4 is currently $12/month before credits or optional extras. [AWS Lightsail pricing](https://aws.amazon.com/lightsail/pricing/)

## Provision

Run these commands from `project/` when ready to create the AWS resources. The AWS account and region must have Lightsail available and permissions to create the resources.

```bash
aws login
aws sts get-caller-identity

# Create a dedicated RSA key if you do not already have one for Lightsail.
ssh-keygen -t rsa -b 4096 -f ~/.ssh/property-ledger-lightsail
export TF_VAR_ssh_public_key="$(cat ~/.ssh/property-ledger-lightsail.pub)"

cp infra/terraform.tfvars.example infra/terraform.tfvars
# Edit infra/terraform.tfvars to set your public IPv4 address as ssh_ingress_cidr (/32).

terraform -chdir=infra init
terraform -chdir=infra validate
terraform -chdir=infra plan -out=deploy.tfplan
terraform -chdir=infra apply deploy.tfplan
```

The SSH key needs to be RSA for Lightsail key import. Keep the private key on your computer. Terraform reads the public key from the environment. State files, variable files and deployment plans are ignored by Git. The provider lock file should be shared with the code.

For a custom domain, point its DNS A record at the Terraform `public_ip` output, set `app_domain` in `infra/terraform.tfvars`, and apply the Terraform plan. The deployment script uses the resulting `app_url` to configure Caddy for both the domain and the static IP.

## Deploy or redeploy

```bash
./scripts/deploy.sh
```

For a different private key path, use `SSH_PRIVATE_KEY_PATH=/path/to/private-key ./scripts/deploy.sh`.

The script waits for host initialization, uploads the required project files, and generates a database password in the host's `.env` on the first deployment. It builds the application image, starts Compose with the [AWS override](compose.aws.yaml), and checks the public health endpoint over HTTPS. Caddy obtains and automatically renews short-lived Let's Encrypt certificates for the static IP and any configured domain. Later deployments reuse the host's environment file, database volume, and certificate storage. The URL is also available from `terraform -chdir=infra output -raw app_url`. [Let's Encrypt IP certificates](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability)

Example persistence check after deployment:

1. Open the URL and select **Import messy sample** in the preloaded catalog.
2. Edit a flagged price, approve the record and refresh the page.
3. Run `./scripts/deploy.sh` again and confirm that the saved decision and property count survive.

## Database and resource lifecycle

The database volume lives on the Lightsail instance's root disk. Before replacing or deleting the instance, take a database backup and store it off the instance. Using `docker compose down -v` deletes the project volume, so use ordinary Compose redeploys for application updates.

The demo starts with synthetic data and uses a shared public catalog. Caddy serves public requests on port 443 and redirects HTTP on port 80. The app and database use the internal container network. SSH uses the configured IPv4 CIDR.

Terraform provisioned the instance in `us-east-2`. The public demo is available at [Property Ledger](https://ledger.wiycs.org).
