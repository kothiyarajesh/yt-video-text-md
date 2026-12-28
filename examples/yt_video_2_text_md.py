from yt_video_text_md import YTVideoTextMD

# Define the URL of the YouTube video or playlist you want to process
video_url = "https://www.youtube.com/watch?v=pzo13OPXZS4"

# Specify the directory where the output Markdown file will be saved
output_directory = "."

# Set the default prefix for the generated Markdown file
markdown_file_name = "yt_video_2_text_md_"

# Optional directory for temporary audio files (used only when no transcript is available)
temporary_audio_directory = None

# Create an instance of YTVideoTextMD and run it
yt_md = YTVideoTextMD(
    url=video_url,
    output_dir=output_directory,
    default_md_file_name=markdown_file_name,
    audio_output_dir=temporary_audio_directory,
)
yt_md.run()
