import datetime

from termcolor import colored


def dbg_print(file='', line=0, **kwargs):
    print(colored(f'time: {datetime.datetime.now(datetime.UTC)} {file}: {line} dbg: ', 'blue'), end='')

    for key, val in kwargs.items():
        print(f'{key}: {val}', end=' ')
    print('')
