
import re


def norm(text):
    text = text.lower().replace("’", "'").replace("‘", "'")
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)  
    return re.sub(r"\s+", " ", text)


def hit(reply, alt):
    alt = norm(alt)
    pat = re.escape(alt)
    if alt[0].isdigit():
        pat = r"(?<![\d.])" + pat  
    if alt[-1].isdigit():
        pat += r"(?!\d)"  
    return re.search(pat, norm(reply)) is not None


def score(reply, must):
    return all(any(hit(reply, alt) for alt in group) for group in must)


if __name__ == "__main__":
    assert score("Revenue was RM82,002 thousand.", [["82002"]])
    assert score("about RM88.33 million", [["88.3 million", "88.33 million"]])
    assert not score("RM188.3 million", [["88.3 million"]])
    assert not score("RM820,020", [["82002"]])
    assert score("Grant Thornton Malaysia PLT", [["grant thornton"]])
    assert score("a loss of RM111,000 (-111 thousand)", [["111"], ["loss"]])
    assert not score("RM111 thousand profit", [["111"], ["loss", "-111"]])
    assert score("Dato’ Dr. Tan Seng Chuan", [["tan seng chuan"]])
    print("score self-check ok")
