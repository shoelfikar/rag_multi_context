from eval import ocr


def test_numbers_are_checked_against_their_spelling():
    text = (
        "paling tinggi 0,5% (nol koma lima persen); 0,546 (nol koma lima persen), 11% (sebelas persen) "
        "Rp10.000,00 (sepuluh ribu rupiah), Rp5.250.000.000,00 (lima miliar dua ratus lima puluh juta rupiah) "
        "Rps00.000.000,00 (lima ratus juta rupiah) 135% (seratus tiga puluh lima persen) 9% (sembilan butir persen)"
    )
    assert [right for right, _ in ocr.spelled_numbers(text)] == [True, False, True, True, True, False, True]
