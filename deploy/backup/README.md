# Off-server backups

Backups on the same server are not backups. This copies the database and files to S3 every night, checks them, and pings an alert service if one is missed.

## One-time setup (about 10 minutes, in the AWS console)
1. **S3 bucket**: S3 > Create bucket, any unique name, region near the server, keep "Block all public access" ON. Under Management add a lifecycle rule that deletes objects after 60 days (or your choice).
2. **Let the server write to it**: IAM > Roles > Create role > AWS service EC2 > a policy that allows only `s3:PutObject`, `s3:GetObject`, `s3:ListBucket` on that bucket. Attach the role to the instance (EC2 > Actions > Security > Modify IAM role). No keys are stored on the server.
3. **Install the CLI on the server**: `sudo apt-get install -y awscli` (or `sudo snap install aws-cli --classic`).
4. **Alerts** (optional but recommended): create a free check at healthchecks.io set to "daily", and copy its ping URL into `HC_URL`. It emails you when a backup does not arrive.

## Run once by hand
```bash
curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/backup/backup_offsite.sh -o ~/backup_offsite.sh && chmod +x ~/backup_offsite.sh
BUCKET=your-bucket-name HC_URL=https://hc-ping.com/your-id ~/backup_offsite.sh
```
## Every night at 02:30
```bash
( crontab -l 2>/dev/null; echo '30 2 * * * BUCKET=your-bucket-name HC_URL=https://hc-ping.com/your-id $HOME/backup_offsite.sh >> $HOME/backup.log 2>&1' ) | crontab -
```
## Restore (test this once on a spare site before you need it)
Download a folder from S3, copy the files into the container, then `bench --site <site> restore <database.sql.gz> --with-private-files <private-files.tar> --with-public-files <files.tar>`.
