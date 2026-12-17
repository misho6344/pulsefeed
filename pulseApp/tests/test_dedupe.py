from app.dedupe import SimhashIndex, hamming, simhash

A = "Scientists discover a new species of deep sea octopus near the Pacific ridge"
A_NEAR = "Scientists discover a new species of deep sea octopus near the Pacific ridge!"
B = "Local team wins the national football championship after dramatic penalty shootout"


def test_identical_and_near_identical_texts_match():
    assert simhash(A) == simhash(A.upper())
    assert hamming(simhash(A), simhash(A_NEAR)) <= 3


def test_different_texts_are_far():
    assert hamming(simhash(A), simhash(B)) > 10


def test_short_text_has_no_hash():
    assert simhash("wow") is None
    assert simhash("") is None


def test_georgian_text_is_hashed():
    assert simhash("საქართველოს ნაკრები გავიდა ევროპის ჩემპიონატის ფინალში ისტორიაში პირველად") is not None


def test_index_finds_duplicate_and_ignores_unrelated():
    idx = SimhashIndex()
    idx.add(1, simhash(A), ts=100)
    idx.add(2, simhash(B), ts=100)
    assert idx.find(simhash(A_NEAR)) == 1
    assert idx.find(simhash("Completely unrelated sentence about cooking pasta at home tonight")) is None


def test_index_finds_all_distance_3_matches():
    """ქათამის ბუდის გარანტია: ნებისმიერი 3-ბიტიანი სხვაობა ნაპოვნია."""
    import random
    rng = random.Random(1)
    idx = SimhashIndex()
    for trial in range(300):
        h = rng.getrandbits(64)
        idx.add(trial, h, 0)
        flipped = h
        for bit in rng.sample(range(64), 3):
            flipped ^= 1 << bit
        assert hamming(h, flipped) == 3
        assert idx.find(flipped) == trial
        # 4 ბიტიანი სხვაობა უკვე დუბლიკატად არ ითვლება
        far = flipped ^ (1 << rng.choice([b for b in range(64) if not ((h ^ flipped) >> b) & 1]))
        assert idx.find(far) is None


def test_prune_removes_old_entries():
    idx = SimhashIndex()
    idx.add(1, simhash(A), ts=10)
    idx.add(2, simhash(B), ts=500)
    assert idx.prune(older_than_ts=100) == 1
    assert len(idx) == 1
    assert idx.find(simhash(A)) is None
    assert idx.find(simhash(B)) == 2
