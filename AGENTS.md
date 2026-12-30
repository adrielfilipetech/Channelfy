## Server maintenance

After each application change, test locally, deploy to the Channelfy server and verify the live result. The user works exclusively on the server. After deployment, remove any local containers created for the task. Preserve unrelated containers and existing data.

For manual Channelfy deployments, run `workdir=$(sh ops/maintenance-dir.sh update)` from the server's project directory and store patches, rollback copies, migration dumps and build logs in "$workdir". Keep scheduled backups in the existing Compose backup directory.
