from tempfile import TemporaryDirectory
from pathlib import Path

from classroom_events.models import TextSegment
from study.salience_core import identify_salience
from study.summary_core import generate_knowledge_cards
from study.storage import SQLiteKnowledgeCardRepository
from study.backup import backup_database, restore_database

from datetime import datetime, timezone, timedelta

# English classroom demonstration data
COURSE_ID = "COURSE_001"
TZ = timezone(timedelta(hours=8))

classroom_segments = [
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S001",
        text="The binary search algorithm is very important because it reduces the search time to O(log n).",
        occurred_at=datetime(2026, 12, 8, 9, 1, 20, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S002",
        text="Today we will look at the overall structure of operating systems.",
        occurred_at=datetime(2026, 12, 8, 9, 3, 15, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S003",
        text="The key concept of database normalization is to reduce data redundancy.",
        occurred_at=datetime(2026, 12, 8, 9, 5, 40, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S004",
        text="Please submit your laboratory report before Friday.",
        occurred_at=datetime(2026, 12, 8, 9, 8, 10, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S005",
        text="Pay special attention to the clock signal in digital circuits.",
        occurred_at=datetime(2026, 12, 8, 9, 10, 25, tzinfo=TZ)
    ),
    TextSegment(
        course_id=COURSE_ID,
        segment_id="S006",
        text="For example, a router forwards packets between different networks.",
        occurred_at=datetime(2026, 12, 8, 9, 12, 30, tzinfo=TZ)
    )
]

def main(folder):
    print("========== Classroom Salience Recognition and Knowledge Card System ==========")

    # Step 1: Recognize classroom segments
    print("\n========== Salience Recognition Results ==========")

    for segment in classroom_segments:
        result = identify_salience(segment.text)

        print(f"\nCourse ID: {segment.course_id}")
        print(f"Segment ID: {segment.segment_id}")
        print(f"Timestamp: {segment.occurred_at.isoformat()}")
        print(f"Content: {segment.text}")
        print(f"Label: {result['label']}")
        print(f"Reason: {result['reason']}")
        print(f"Method: {result['method']}")

    # Step 2: Generate knowledge cards
    cards = generate_knowledge_cards(
        classroom_segments,
        identify_salience
    )

    print("\n========== Knowledge Card Generation Results ==========")

    for card in cards:
        print("\n------------------------------")
        print(f"Card ID: {card['card_id']}")
        print(f"Course ID: {card['course_id']}")
        print(f"Source Segment: {card['source_segment_id']}")
        print(f"Timestamp: {card['occurred_at']}")
        print(f"Title: {card['title']}")
        print(f"Content: {card['content']}")
        print(f"Category: {card['category']}")
        print(f"Reason: {card['reason']}")
        print(f"Method: {card['method']}")

    print(f"\nTotal knowledge cards generated: {len(cards)}")

    if not cards:
        print("No important knowledge cards were generated. Stop the demonstration.")
        return

    # Step 3: Save cards to SQLite
    demo_db_path = folder / "demo_knowledge_cards.db"
    repository = SQLiteKnowledgeCardRepository(demo_db_path)

    for card in cards:
        repository.save(card)

    print("\n========== Database Saving Results ==========")
    print(f"Successfully saved {len(cards)} knowledge cards.")

    # Step 4: Read cards from database
    saved_cards = repository.list_for_course(COURSE_ID)

    print("\n========== Database Reading Results ==========")
    print(f"Total cards in database: {len(saved_cards)}")

    for card in saved_cards:
        print(f"\nCard ID: {card['card_id']}")
        print(f"Content: {card['content']}")

    # Step 5: Demonstrate updating and version history
    print("\n========== Update and Version History ==========")

    demo_card_id = saved_cards[0]["card_id"]

    repository.update(
        demo_card_id,
        {"title": "[Demo Update] " + saved_cards[0]["title"]}
    )

    print(f"\nUpdated card: {demo_card_id}")

    version1 = repository.get_version(demo_card_id, 1)
    version2 = repository.get_version(demo_card_id, 2)

    print("\nBefore update (Version 1):")
    print(version1["title"])

    print("\nAfter update (Version 2):")
    print(version2["title"])

    print("\nVersion history verified.")

    # Step 6: Demonstrate database backup and restoration
    print("\n========== Database Backup and Restoration ==========")

    backup_path = folder / "demo_knowledge_cards_backup.db"

    backup_database(demo_db_path, backup_path)
    print(f"Database backup successful: {backup_path}")

    before_count = len(repository.list_for_course(COURSE_ID))
    print(f"Cards before deletion: {before_count}")

    repository.delete(demo_card_id)

    after_delete = len(repository.list_for_course(COURSE_ID))
    print(f"Cards after deletion: {after_delete}")

    restore_database(backup_path, demo_db_path)

    repository = SQLiteKnowledgeCardRepository(demo_db_path)
    restored_cards = repository.list_for_course(COURSE_ID)

    print(f"Cards after restoration: {len(restored_cards)}")

    restored_card = repository.get(demo_card_id)
    print(f"Restored card title: {restored_card['title']}")

    print("Database backup and restoration successful.")
    print("\n========== Demonstration Completed ==========")

if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        main(Path(folder))
