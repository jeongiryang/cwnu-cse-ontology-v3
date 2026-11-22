import argparse
from pathlib import Path
from .bank import Bank,HERE,OUT,save
from .plans import planning
from .academic import academics
from .ledgers import ledgers
from .open_cases import open_cases


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--sheet-input",type=Path,required=True)
    args=p.parse_args()
    b=Bank(260752907,"S5")
    planning(b,[40,48,40,48,45,36])
    academics(b,55,35,60)
    sheets=ledgers(b,45)
    open_cases(b,48)
    OUT.mkdir(exist_ok=True,parents=True)
    b.finish(HERE/"first500.json",500)
    save(args.sheet_input,sheets)

if __name__=="__main__":main()
