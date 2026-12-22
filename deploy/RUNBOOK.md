# TiTechERP production runbook

Status: written, **not yet exercised**. Every step below must be rehearsed on staging first.

## Branch flow
`develop` (integration) -> `titecherp-staging` (auto-deploys to staging) -> `production` (auto-deploys to production).
Merge into `production` only from `titecherp-staging`, after it passed on staging.

## One-time AWS setup (you run these in the AWS console or CLI; nothing here is automated)
1. **Region**: eu-central-1 (Frankfurt).
2. **Server**: a new EC2 Ubuntu instance for production, separate from staging. Encrypted EBS, 60 GiB or more. Attach an Elastic IP.
3. **Address**: Let's Encrypt **refuses AWS hostnames** (`*.compute.amazonaws.com`: "forbidden by policy"), so an AWS hostname cannot get a certificate. For a test, use `<ip-with-dashes>.sslip.io` (free third-party DNS that resolves to your Elastic IP; verified working for `clouderp.titechdigital.it`). The **Elastic IP is required**, otherwise the name changes when the instance stops and the Enable Banking callback breaks. Security group **inbound 80 and 443 must be open before Caddy can get its certificate** (a "Timeout during connect" in `docker logs caddy` means they are closed). Set `SITE_DOMAIN`, the Caddy site name and the Frappe `host_name` to that name. Before real customers, buy a domain: sslip.io is a third-party service with shared rate limits, and SES email signing (SPF, DKIM, DMARC) needs your own domain. Moving later only means changing `SITE_DOMAIN` and re-registering the bank callback URL.
4. **Security group**: allow inbound 80 and 443 from anywhere; **no inbound 22**. Reach the server through AWS Systems Manager Session Manager.
5. **Instance role**: AmazonSSMManagedInstanceCore, plus read access to the ECR repository and write access to the backup bucket.
6. **ECR repository** for the image, and a private **S3 bucket** for backups (versioned, encrypted, lifecycle rule to expire old backups).
7. **GitHub OIDC role** for the workflow: trust only `repo:TiTechDigital/ERPTiTech` on the `production` and `titecherp-staging` branches. Permissions: push to that ECR repository and `ssm:SendCommand` / `ssm:GetCommandInvocation` on that instance only.
8. **AWS Backup**: daily EBS snapshots of the instance volume.
9. **Secrets**: store the database password, admin password and the Enable Banking application ID in SSM Parameter Store. The Enable Banking PEM goes at `/opt/titecherp-secrets/enable-banking.pem` (mode 600) and stays outside Git and the image.
10. **Server folder**: clone frappe_docker (at the pinned commit) into `/opt/titecherp`, copy `compose.override.yml`, `Caddyfile` and `deploy.sh` from `deploy/`, and write `/opt/titecherp/.env` with `CUSTOM_IMAGE`, `CUSTOM_TAG`, `SITE_DOMAIN` and the database settings.
11. **Alarms**: CloudWatch alarms for disk, CPU and a health check on `https://<domain>/api/method/ping`, notifying your email.

## GitHub settings (you set these; I cannot)
- Protect `titecherp-staging` and `production`: require a pull request, require status checks, block force pushes.
- Environments: `staging`, `production`. Optional: required reviewers on `production` if you want a human click before a live deploy.
- Repository variables: `DEPLOY_ENABLED` (set to `true` only when everything above is ready), `AWS_DEPLOY_ROLE_ARN`, `AWS_REGION`, `ECR_REPOSITORY`, `EC2_INSTANCE_ID`, `SITE_NAME`, `SITE_DOMAIN`, `BACKUP_BUCKET`, `FRAPPE_DOCKER_REF`. Use environment-level values so staging and production differ.

## What a deploy does
Build image from the commit -> push to ECR -> SSM runs `deploy.sh`: backup to S3, switch image, migrate, health check. If migrate or the health check fails, the **code** reverts to the previous tag. The **database is not restored automatically**, because a migration may have changed it.

## Restore from a backup (rehearse before launch)
1. Fetch the tar from S3 and extract the database dump and files.
2. On a throwaway site first: `bench --site <site> restore <dump.sql.gz> --with-private-files <private.tar> --with-public-files <public.tar>`.
3. Open the site, check a few records, check the Bank Account sync state.

## First production release checklist
- [ ] Suggested match click-through passed on staging.
- [ ] Backup and restore rehearsed on a throwaway site.
- [ ] HTTPS works and the HTTP URL redirects to it.
- [ ] Health alarm fires when you stop the backend (test once).
- [ ] Enable Banking stays Mock ASPSP only; production application not yet requested.
- [ ] Admin password changed; sample data only until backups are proven.
- [ ] Rollback tag noted before the first deploy.
