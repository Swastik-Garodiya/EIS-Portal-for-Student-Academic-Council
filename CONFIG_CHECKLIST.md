# School configuration

- Set the production database URL and academic year in the service environment.
- Configure the public Supabase resource bucket and server-side storage credential.
- Supply Gmail SMTP credentials when ready for password recovery and assignment notifications.
- Set the HTTPS portal origin and secure session cookies behind Nginx.
- Add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` (with Authorized Redirect URI `<origin>/auth/google/callback` in Google Cloud Console) for Google sign-in.
- Confirm the official post, SR number, registered Gmail address, grade and section before creating each council member.
- Edit the question lists in `council_portal/question_configs.py` when the final school questions are ready.
