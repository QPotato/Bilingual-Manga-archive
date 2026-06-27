from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("advanced", views.advanced, name="advanced"),
    path("about", views.about, name="about"),
    # Listing / filter pages
    path("manga-genre/<path:slug>", views.filter_genre, name="genre"),
    path("manga-author/<path:slug>", views.filter_author, name="author"),
    path("manga-artist/<path:slug>", views.filter_artist, name="artist"),
    path("manga-status/<path:slug>", views.filter_status, name="status"),
    path("manga-release/<path:slug>", views.filter_release, name="release"),
    # Reader / detail
    path("manga/<path:slug>", views.manga_detail, name="manga"),
    # Study-workbook PDF export (manga-to-workbook integration)
    path("workbook/<str:enid>", views.workbook_export, name="workbook_export"),
    path("workbook/<str:enid>/builder", views.workbook_builder, name="workbook_builder"),
    path("workbook/<str:enid>/chapters", views.workbook_chapters, name="workbook_chapters"),
    path("workbook/<str:enid>/preview", views.workbook_preview, name="workbook_preview"),
    # Image + data serving (files assumed already present on disk)
    path("ipfs/<path:rel_path>", views.ipfs_file, name="ipfs_file"),
    path("covers/<path:rel_path>", views.cover_file, name="cover_file"),
    path("ocr/<str:cid>", views.ocr_file, name="ocr_file"),
    path("json/<str:filename>", views.json_file, name="json_file"),
]
