# Cloudflare R2 Upload

Uploads new photos and collages to a private Cloudflare R2 bucket and shows their public link as QR code. The website behind
`PHOTOS_BASE_URL` serves the files, it is not part of this app.

## Setup

1. Create the text file `.photobooth/r2.env` in the home folder of the user that runs the app, on Windows for example
   `C:\Users\<name>\.photobooth\r2.env`. Do not put it into the data folder of the app: the file manager of the admin page can open
   everything there.

   ```
   R2_ACCOUNT_ID=
   R2_BUCKET=
   R2_ACCESS_KEY_ID=
   R2_SECRET_ACCESS_KEY=
   PHOTOS_BASE_URL=https://photos.example.com
   ```

   The key needs permission to read and write objects of this bucket only.
2. Enable the plugin in the admin page and restart the app. Changes of `r2.env` also need a restart.
3. The dashboard shows how many photos wait for their upload and the last error.

## Behavior

- Only photos taken while the plugin is enabled are uploaded. Animations, videos and hidden captures of a collage are not.
- Every revision of a photo gets its own random name, stored in the database table `r2uploads`. Names are never used twice, because
  the files are cached publicly.
- Files of 10 MB or more are uploaded as smaller JPEG.
- The QR code is shown after R2 confirmed the file. The frontend asks for the link once after a photo is displayed, so the
  answer is delayed until then (*Link Wait Time*). If it takes longer, open the photo in the gallery again.
- Uploads run in the background and are repeated until they succeed, also after a restart.
- The plugin never deletes anything from the bucket, not even if the photo is deleted in the gallery. The table keeps the name.
  To delete a photo everywhere, delete the object from the bucket and clear it from the cache of the website.

Do not use the bucket as a remote of the Synchronizer plugin, because that deletes files it does not know.
