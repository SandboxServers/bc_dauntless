

def test_a_folder_is_listed_as_the_original_answers_it():
    from engine.net.file_check import _as_listed

    # As seen in scripts/ships/Hardpoints: "akira" first although "G" and "_"
    # come before it by their codes.
    on_disk = ["__init__.pyc", "ambassador.pyc", "GenericTemplate.pyc",
               "akira.pyc", "amagon.pyc"]
    assert _as_listed(on_disk, str) == [
        "akira.pyc", "GenericTemplate.pyc", "__init__.pyc", "amagon.pyc",
        "ambassador.pyc"]
    assert _as_listed([], str) == []
