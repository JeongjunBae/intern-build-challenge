# AWS deployment

The Terraform configuration creates an Ubuntu 24.04 Lightsail instance (`small_3_0`, 2 GB RAM), a static public IPv4 address, an imported RSA SSH key and firewall rules for HTTP and the deployer's SSH CIDR. The launch script installs Docker and Compose. PostgreSQL is available only on the internal container network and stores its data on a named volume on the instance's persistent disk.

The AWS 2 GB Linux bundle with public IPv4 is currently $12/month before credits or optional extras. [AWS Lightsail pricing](https://aws.amazon.com/lightsail/pricing/)

## Provision

Run these commands from the repository root when ready to create the AWS resources. The AWS account and region must have Lightsail available and permissions to create the resources.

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

## Deploy or redeploy

```bash
./scripts/deploy.sh
```

For a different private key path, use `SSH_PRIVATE_KEY_PATH=/path/to/private-key ./scripts/deploy.sh`.

The script waits for host initialization, uploads the required project files, generates a database password in the host's `.env` on the first deployment, builds the frontend and backend image, starts Compose, and verifies the public health endpoint. It reuses the same Compose project name and database volume on later deployments so existing properties and review history persist. The URL is also available from `terraform -chdir=infra output -raw app_url`.

Example persistence check after deployment:

1. Open the URL and load the sample data.
2. Edit a flagged price, approve the record and refresh the page.
3. Run `./scripts/deploy.sh` again and confirm that the saved decision and property count survive.

## Database and resource lifecycle

The database volume lives on the Lightsail instance's root disk. Before replacing or deleting the instance, take a database backup and store it off the instance. Using `docker compose down -v` deletes the project volume, so use ordinary Compose redeploys for application updates.

The app is a synthetic-data HTTP demo. Public requests reach port 80. SSH uses the configured IPv4 CIDR and the database has no published port. HTTPS and authenticated user roles are future production work.

The configuration has passed `terraform init -backend=false`, `terraform validate` and `terraform fmt -check`. Cloud-dependent planning and deployment require AWS authentication and have yet to be executed.
