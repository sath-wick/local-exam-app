#!/usr/bin/env python3
"""Seed one short demo paper and three students.
Run from the app directory: python seed.py
Use --reset to remove existing LocalExam rows first.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--reset', action='store_true', help='delete existing LocalExam data before seeding')
    args = parser.parse_args()
    server.init_db()
    with server.db_connect() as con:
        if args.reset:
            con.execute('DELETE FROM answers')
            con.execute('DELETE FROM attempts')
            con.execute('DELETE FROM questions')
            con.execute('DELETE FROM tests')
            con.execute('DELETE FROM students')
        existing = con.execute('SELECT COUNT(*) AS count FROM tests').fetchone()['count']
        if not existing:
            now = server.iso(server.utc_now())
            test_id = con.execute(
                "INSERT INTO tests(title,duration_seconds,test_pin,is_active,created_at) VALUES(?,?,?,?,?)",
                ('Computer Lab Check-in · Fundamentals', 600, '', 1, now),
            ).lastrowid
            questions = [
                ('mcq', 'Which layer is responsible for reliable end-to-end delivery in the TCP/IP model?', ['Application', 'Transport', 'Internet', 'Link'], 'Transport', 1, ''),
                ('mcq', 'What does a primary key identify in a relational table?', ['A duplicate row', 'A unique row', 'A database file', 'A query'], 'A unique row', 1, ''),
                ('subjective', 'In two or three sentences, explain why saving a draft answer on the server is useful in a lab test.', [], '', 2, 'Look for a clear explanation of resilience to refreshes, connection jitter, or browser failure.'),
            ]
            for order, (kind, prompt, options, correct, marks, rubric) in enumerate(questions):
                con.execute(
                    'INSERT INTO questions(test_id,q_type,prompt,options_json,correct_option,max_marks,rubric,sort_order) VALUES(?,?,?,?,?,?,?,?)',
                    (test_id, kind, prompt, server.json.dumps(options), correct, marks, rubric, order),
                )
        names = [('Asha Rao', '07', '10', 'A'), ('Ravi Kumar', '08', '10', 'A'), ('Meera Shah', '09', '10', 'A')]
        for name, roll, class_name, section in names:
            if not con.execute('SELECT 1 FROM students WHERE name=? AND roll_no=?', (name, roll)).fetchone():
                con.execute('INSERT INTO students(name,roll_no,class_name,section,created_at) VALUES(?,?,?,?,?)', (name, roll, class_name, section, server.iso(server.utc_now())))
    print(f'Seeded database: {server.DB_PATH}')
    print('Admin PIN: 1234 (override with LOCALEXAM_ADMIN_PIN before starting the server)')
    print('Active paper: Computer Lab Check-in · Fundamentals (10 minutes)')


if __name__ == '__main__':
    main()
