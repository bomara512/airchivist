# Re-export the full public API so all existing import paths continue to work:
#   from webapp import db as _db  →  _db.get_all_videos(...)
#   from webapp.db import get_all_videos, MatchType, ...

from crawler.models import FetchStatus, MatchType
from webapp.db.aliases import (
    add_alias,
    delete_alias,
    find_alias,
)
from webapp.db.channel_explore import get_explore, refresh_explore, skip_explore
from webapp.db.channels import (
    archive_channel,
    count_channels,
    delete_channel,
    get_bookmarked_channel,
    get_channel,
    get_channels_page,
    put_channel_back,
    record_channel_opened,
    restore_channel,
    set_channel_favorite,
    update_channel_from_video,
    upsert_channel,
)
from webapp.db.connection import prepare_connection
from webapp.db.groups import (
    add_canonical_to_group,
    create_tag_group,
    delete_tag_group,
    get_tag_groups,
    get_ungrouped_canonicals,
    new_tag_group,
    rename_tag_group,
)
from webapp.db.schema import init_webapp_tables
from webapp.db.tags import (
    add_video_tag,
    collapse_case_variants,
    create_canonical_tag,
    create_tag,
    delete_tag,
    get_canonical_tags_for_filter_grouped,
    get_canonical_tags_for_video,
    get_tag_names,
    get_tags_for_video,
    get_unclassified_tags,
    get_video_titles_for_tag,
    link_youtube_tag,
    merge_tags,
    remove_video_tag,
)
from webapp.db.video_changes import (
    VideoChange,
    Was,
    add_to_watch_later,
    change_video,
    hide_video,
    put_back,
    record_visit,
    remove_from_watch_later,
    reorder_watch_later,
    set_favorite,
    unhide_video,
)
from webapp.db.videos import (
    add_video,
    count_choices,
    count_hidden_videos,
    count_videos,
    delete_video,
    generate_rediscover_shelf,
    get_all_videos,
    get_counts,
    get_current_rediscover_shelf,
    get_hidden_videos,
    get_video_by_id,
    get_video_channel_names,
    get_videos_status_batch,
    get_watch_later_queue,
    get_watch_later_video_ids,
    is_in_watch_later,
    refresh_rediscover_shelf,
)

__all__ = [
    # re-exported from crawler
    "FetchStatus", "MatchType",
    # aliases
    "add_alias", "delete_alias", "find_alias",

    # groups
    "add_canonical_to_group", "create_tag_group", "delete_tag_group", "get_tag_groups",
    "get_ungrouped_canonicals", "new_tag_group", "rename_tag_group",
    # schema
    "init_webapp_tables",
    # tags
    "add_video_tag", "collapse_case_variants", "create_canonical_tag", "create_tag",
    "delete_tag",
    "get_canonical_tags_for_filter_grouped", "get_canonical_tags_for_video",
    "get_tag_names",
    "get_tags_for_video", "get_unclassified_tags", "link_youtube_tag",
    "get_video_titles_for_tag", "merge_tags", "remove_video_tag",
    # channels
    "get_channel", "upsert_channel", "update_channel_from_video", "get_bookmarked_channel",
    "get_channels_page", "count_channels", "set_channel_favorite", "archive_channel",
    "put_channel_back", "restore_channel", "delete_channel", "record_channel_opened", "get_explore", "refresh_explore", "skip_explore",
    # videos
    "prepare_connection", "count_choices", "add_to_watch_later", "add_video",
    "count_hidden_videos", "count_videos", "delete_video", "generate_rediscover_shelf",
    "get_video_channel_names", "get_all_videos", "get_current_rediscover_shelf", "get_hidden_videos",
    "get_counts", "get_video_by_id", "get_videos_status_batch", "set_favorite",
    "get_watch_later_queue", "get_watch_later_video_ids", "hide_video", "is_in_watch_later",
    "record_visit", "refresh_rediscover_shelf",
    "VideoChange", "Was", "change_video", "put_back", "remove_from_watch_later", "reorder_watch_later", "unhide_video",
]
