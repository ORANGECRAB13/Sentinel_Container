"""Extended FAQ lookup tool.

Contains ~30 additional FAQs beyond the top-20 embedded in the system prompt.
Returns the best matching answer string.
"""

from __future__ import annotations

from app.logging_config import logger

# Extended FAQ knowledge base (beyond top-20 in system prompt)
_EXTENDED_FAQS: dict[str, str] = {
    "special consideration": (
        "Apply for Special Consideration via myUNSW if illness or misadventure affects "
        "your assessment. You must apply within 3 days of the assessment due date and "
        "provide supporting documentation such as a medical certificate."
    ),
    "plagiarism": (
        "UNSW uses Turnitin for plagiarism detection. Academic misconduct can result in "
        "penalties ranging from a mark reduction to exclusion. Refer to the Student Code "
        "of Conduct and the Academic Integrity Policy at student.unsw.edu.au/plagiarism."
    ),
    "course outline": (
        "Course outlines are available on the UNSW Handbook at handbook.unsw.edu.au and "
        "on each course's Moodle page. They are typically published 1-2 weeks before term."
    ),
    "moodle": (
        "Moodle is UNSW's learning management system. Access it at moodle.telt.unsw.edu.au "
        "using your zID and zPass. Contact the TELT Gateway team if you cannot see your courses."
    ),
    "textbooks": (
        "The UNSW Bookshop is located on the lower ground floor of the Quadrangle Building. "
        "Many courses also have digital textbooks available through the library's online resources."
    ),
    "student email": (
        "Your student email is z1234567@unsw.edu.au (replace with your zID). Access it via "
        "Outlook at outlook.office365.com. Your email remains active for 6 months after graduation."
    ),
    "printing": (
        "Printing is available at all UNSW libraries via the PaperCut system. Load credit at "
        "print.unsw.edu.au. Black and white prints cost $0.08 per page, colour $0.40 per page."
    ),
    "clubs and societies": (
        "Arc UNSW manages over 300 clubs and societies. Browse and join at clubs.arc.unsw.edu.au. "
        "O-Week is the best time to sign up. Most clubs have a $5-$10 annual membership fee."
    ),
    "o-week": (
        "Orientation Week (O-Week) runs the week before each Term 1. It includes campus tours, "
        "faculty welcomes, club stalls, and social events. Check orientation.unsw.edu.au for the schedule."
    ),
    "lost property": (
        "Lost property is handled by UNSW Security at Gate 2, High Street. Call (02) 9385 6000. "
        "Items found in the library are held at the Library Service Desk for 30 days."
    ),
    "student hub": (
        "The Student Hub (previously The Nucleus) on Level 2 of the Chancellery provides "
        "one-stop support for enrolment, fees, ID cards, and general enquiries."
    ),
    "scholarship": (
        "UNSW offers scholarships for academic merit, equity, and specific disciplines. "
        "Browse and apply at scholarships.unsw.edu.au. Most applications open in August-September "
        "for the following year."
    ),
    "credit transfer": (
        "Apply for credit transfer (advanced standing) via myUNSW. You need official transcripts "
        "and course outlines from your previous institution. Processing takes 4-6 weeks."
    ),
    "program transfer": (
        "Internal program transfers are managed through myUNSW during the transfer application "
        "period (typically November-January). Check the minimum entry requirements for your "
        "target program."
    ),
    "study abroad": (
        "UNSW Global offers study abroad and exchange programs in over 50 countries. "
        "Apply at global.unsw.edu.au. Applications close in March for Semester 2 and "
        "September for Semester 1."
    ),
    "food on campus": (
        "UNSW has numerous food outlets including the Quad Food Court, Mathews Food Court, "
        "and outlets along Library Walk. Village Green hosts food trucks on weekdays."
    ),
    "gym and sport": (
        "UNSW Fitness & Aquatic Centre is located on Botany Street. Student memberships start "
        "at $16/week. Casual visit is $15. They offer group fitness, swimming, and gym facilities."
    ),
    "childcare": (
        "UNSW Early Years operates two childcare centres on campus for children aged 0-5. "
        "Waitlists can be long so apply early at earlyyears.unsw.edu.au."
    ),
    "religious services": (
        "The UNSW Multifaith Chaplaincy is in the Squarehouse (Room 203). Prayer rooms are "
        "available in the Library (Level 2) and Old Main Building. A Muslim prayer space is "
        "in the Squarehouse."
    ),
    "safety on campus": (
        "UNSW Security operates 24/7. Call (02) 9385 6000 or use the SafeZone app for "
        "emergencies. Blue-light emergency phones are located across campus."
    ),
    "hdr candidature": (
        "Higher Degree Research students should contact the Graduate Research School at "
        "research.unsw.edu.au/hdr. Candidature milestones include confirmation (12 months) "
        "and annual progress reviews."
    ),
    "academic standing": (
        "Academic standing is assessed at the end of each term. Students who fail 50% or more "
        "of their courses may be placed on academic probation. Two consecutive terms of poor "
        "performance may result in exclusion."
    ),
    "wam calculation": (
        "Your Weighted Average Mark (WAM) is calculated using the formula on the UNSW website. "
        "Generally, WAM = sum(mark x UOC) / sum(UOC) for all graded courses."
    ),
    "supplementary exam": (
        "Supplementary exams are offered at the discretion of the course convenor, usually for "
        "students who narrowly failed (45-49). Check your myUNSW results page for eligibility."
    ),
    "zpass reset": (
        "Reset your zPass at iam.unsw.edu.au using your registered recovery options. If locked "
        "out, visit the IT Service Desk in the Library with photo ID."
    ),
    "census date": (
        "The census date is the deadline for course changes without financial penalty. It falls "
        "on the Sunday of Week 4 each term. After this date, you will be liable for tuition fees."
    ),
    "ventilation and air conditioning": (
        "Building maintenance including HVAC issues should be reported to Estate Management "
        "at (02) 9385 5111 or via the FM Assist portal."
    ),
    "mail and parcels": (
        "Student mail and parcels can be sent to UNSW PO Box addresses. On-campus residents "
        "receive mail at their college mail room. General deliveries go to Central Services, "
        "Gate 11, Botany Street."
    ),
    "volunteering": (
        "UNSW Volunteering is managed by Arc. Browse opportunities at volunteer.arc.unsw.edu.au. "
        "Volunteering can count towards the UNSW Advantage Award."
    ),
    "mental health support": (
        "Beyond counselling, UNSW offers the Wellbeing and Mental Health team, peer support "
        "via WellChat, and 24/7 crisis lines including Lifeline (13 11 14) and Beyond Blue "
        "(1300 22 4636)."
    ),
}


async def faq_lookup(*, query: str, call_sid: str = "") -> str:
    """Search the extended FAQ database for the best matching answer.

    Uses simple keyword matching. Returns the best answer or a fallback message.
    """
    query_lower = query.lower()

    # Score each FAQ by keyword overlap
    best_score = 0
    best_answer = ""

    for topic, answer in _EXTENDED_FAQS.items():
        topic_words = set(topic.lower().split())
        query_words = set(query_lower.split())
        overlap = len(topic_words & query_words)

        # Also check if any topic word appears as a substring in the query
        substring_bonus = sum(
            1 for tw in topic_words if tw in query_lower
        )

        score = overlap + substring_bonus
        if score > best_score:
            best_score = score
            best_answer = answer

    if best_score == 0:
        # Fallback: check if any FAQ topic is a substring of the query
        for topic, answer in _EXTENDED_FAQS.items():
            if topic.lower() in query_lower:
                logger.info("FAQ substring match for query: %s -> %s", query, topic)
                return answer

        logger.info("No FAQ match found for query: %s", query)
        return (
            "I don't have specific information on that topic in my knowledge base. "
            "I'd recommend contacting the Student Hub at (02) 9385 8500 or visiting "
            "student.unsw.edu.au for more details."
        )

    logger.info("FAQ matched for query: %s (score=%d)", query, best_score)
    return best_answer
