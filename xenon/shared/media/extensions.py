"""Common local media suffix hints; probing remains authoritative."""

VIDEO_EXTENSIONS = frozenset(
    ".mp4 .mkv .mov .avi .webm .m4v .mpg .mpeg .ts .m2ts .wmv .flv .ogv .3gp".split()
)
AUDIO_EXTENSIONS = frozenset(
    ".mp3 .wav .flac .aac .m4a .ogg .opus .wma .aiff .aif .ac3 .mka .alac .aifc".split()
)
IMAGE_PROBE_EXTENSIONS = frozenset(
    ".jpg .jpeg .png .gif .webp .bmp .tif .tiff .avif .ico".split()
)
AMBIGUOUS_MEDIA_EXTENSIONS = frozenset({".ts"})
IMAGE_EXTENSIONS = IMAGE_PROBE_EXTENSIONS | frozenset(
    ".svg .heic .heif .jxl .psd .raw .dng .cr2 .nef".split()
)
