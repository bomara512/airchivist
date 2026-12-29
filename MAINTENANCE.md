# Airchivist — Tag Maintenance Guide

## How tags flow in

1. A video is added (extension, bookmarklet or crawler). Its YouTube tags are stored as they are.
2. It gets every Tag that includes one of those YouTube tags. Nothing needs running.
3. YouTube tags that no Tag includes, on two or more videos, collect in **Unsorted** on `/tags`.

---

## The signal

The number beside **Unsorted** on `/tags`. YouTube tags on only one video aren't counted; most mean nothing. To find the useful ones, open a Tag and look in **Could include**.

---

## Steady-state maintenance (small batches)

Open `/tags`. For each YouTube tag in Unsorted:

- **Enter** accepts the AI's suggestion, **1**–**3** pick one of the Tags offered, and **/** finds another or makes a new one.
- **I** ignores it, **S** skips it, **U** undoes the last action.
- Tick several (shift-click for a range) to add them all to one Tag, or drag them onto it. Dropping them on a group heading makes a new Tag there.

**Suggest Tags** asks the AI about the ones it hasn't seen (requires `ANTHROPIC_API_KEY`). It runs only when clicked.

To tidy one Tag, open it. **Included** lists its YouTube tags: every video with one of them has the Tag. **Could include** lists ones that might belong, and **Excluded** is what you turned down. **In two Tags** shows YouTube tags that another Tag also includes; moving one settles it.

---

## Periodic batch pass (large backlogs)

Run the CLI tool after adding many videos or when the Unsorted count is large (it needs `pip install -e ".[ai]"`):

```bash
export ANTHROPIC_API_KEY=sk-ant-...

# See current state
python tools/tag_categorizer.py stats --db airchivist.db

# LLM categorization pass (adjust --min-videos as needed)
python tools/tag_categorizer.py suggest --db airchivist.db --min-videos 2

# Interactive review: a)pprove  r)ename  e)dit members  s)kip  q)uit
python tools/tag_categorizer.py review proposals.json

# Apply to live DB
python tools/tag_categorizer.py apply approved.json --db airchivist.db
```

The `suggest` command sends each tag with sample video titles so the LLM can disambiguate by content, not just tag name. Review takes ~5 min for 30–50 proposals.

---

## Groups

New Tags are ungrouped unless you choose a group. Drag a Tag onto a group on `/tags`, or open it and pick one from the list. **Suggest groups** asks the AI to place the ungrouped ones (requires `ANTHROPIC_API_KEY`); one Undo reverses it.

---

## Per-video corrections

Right-click a Tag on a video card to see which YouTube tag it comes from, and to remove it. Right-click the card to add a Tag or put back one you removed. These always win over what Tags include.

If a Tag is wrong on many videos, choose **Open Tag**. Exclude the YouTube tag that causes it if it is never right, or tick the wrong videos and choose **Remove** if it sometimes is.

---

## Reference: what lives where

| Concern | Location |
|---|---|
| Sorting, Tags, groups | `/tags` |
| Tags on one video | Right-click its card |
| Bulk CLI categorization | `tools/tag_categorizer.py` |
| How Tags are worked out | `docs/architecture/webapp.md`, `docs/adr/0001-compute-video-tags.md` |
| What the words mean | `GLOSSARY.md` |
