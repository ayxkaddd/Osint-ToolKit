from utils.blowfish import Blowfish, _pi_words


def test_the_tables_are_pi():
    words = _pi_words()
    assert (words[0], words[17], words[18], words[-1]) == (0x243F6A88, 0x8979FB1B, 0xD1310BA6, 0x3AC372E6)


def test_standard_vectors():
    for key, plain, cipher in (("0000000000000000", "0000000000000000", "4ef997456198dd78"),
                               ("ffffffffffffffff", "ffffffffffffffff", "51866fd5b85ecb8a"),
                               ("0123456789abcdef", "1111111111111111", "61f9c3802281b096")):
        box = Blowfish(bytes.fromhex(key))
        assert box.encrypt(bytes.fromhex(plain)).hex() == cipher
        assert box.decrypt(bytes.fromhex(cipher)).hex() == plain
