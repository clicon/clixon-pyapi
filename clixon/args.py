import argparse
import logging
import os
import sys

from typing import Optional

import clixon.parser as parser

from clixon.element import Element
from clixon.log import get_log_factory
from clixon.version import __version__


def __update_from_configfile(opt: Optional[str] = None):
    """
    Update global arguments from configuration file.

    :param opt: Option
    :type opt: str
    :return: None
    :rtype: None

    """
    if not global_args.get("configfile"):
        return

    sockpath, modulepaths, modulefilter, pidfile = __parse_config(
        global_args.get("configfile"), opt, global_args.get("configdir")
    )
    global_args["sockpath"] = sockpath
    global_args["modulepaths"] = modulepaths
    global_args["modulefilter"] = modulefilter
    global_args["pidfile"] = pidfile


CONFIG_OPTIONS = (
    "CLICON_SOCK",
    "CONTROLLER_PYAPI_MODULE_PATH",
    "CONTROLLER_PYAPI_MODULE_FILTER",
    "CONTROLLER_PYAPI_PIDFILE",
)


def __read_config_file(filename: str) -> Element:
    """
    Parse a Clixon configuration file.

    :param filename: Configuration file
    :type filename: str
    :return: The <clixon-config> element
    :rtype: Element

    """

    try:
        return parser.parse_file(filename).clixon_config
    except AttributeError as e:
        print(f"Could not parse configuration file {filename}: {e}")
        sys.exit(1)


def __config_options(config: Element) -> dict:
    """
    Get the pyapi options present in a <clixon-config> element.

    :param config: The <clixon-config> element
    :type config: Element
    :return: Option values keyed by option name
    :rtype: dict

    """

    values = {}
    for name in CONFIG_OPTIONS:
        elements = config.get_elements(name)
        if elements:
            values[name] = elements[-1].cdata
    return values


def __parse_config(
    configfile: str, argname: Optional[bool] = "", configdir: Optional[str] = None
) -> tuple:
    """
    Parse configuration file and configuration directory.

    The configuration directory is given by configdir, or else by
    CLICON_CONFIGDIR in the main configuration file. If given, all files
    ending with .xml in the directory are loaded alphabetically after the
    main configuration file, and their values overwrite earlier values.

    :param configfile: Configuration file
    :type configfile: str
    :param argname: Argument name
    :type argname: str
    :param configdir: Configuration directory, overrides CLICON_CONFIGDIR
    :type configdir: str
    :return: Tuple with configuration
    :rtype: tuple

    """

    # Jupyter sucks
    if "jupyter" in configfile:
        if argname == "sockpath":
            print("Looks like you are running this from Jupyter.")
            print(
                "I'll fall back to the default configuration file",
                "since Jupyter messes with sys.argv.",
            )
        configfile = "/usr/local/etc/clixon/controller.xml"

    config = __read_config_file(configfile)
    values = __config_options(config)

    # CLICON_CONFIGDIR is only read from the main configuration file
    if configdir is None:
        elements = config.get_elements("CLICON_CONFIGDIR")
        if elements:
            configdir = elements[0].cdata

    if configdir:
        if not os.path.isdir(configdir):
            print(f"Configuration directory {configdir} does not exist")
            sys.exit(1)
        # Files are loaded alphabetically, later values overwrite earlier
        for filename in sorted(os.listdir(configdir)):
            path = os.path.join(configdir, filename)
            if not filename.endswith(".xml") or not os.path.isfile(path):
                continue
            values.update(__config_options(__read_config_file(path)))

    missing = [name for name in CONFIG_OPTIONS if name not in values]
    if missing:
        print(f"Could not parse configuration file: missing {', '.join(missing)}")
        sys.exit(1)

    return (
        values["CLICON_SOCK"],
        [values["CONTROLLER_PYAPI_MODULE_PATH"]],
        values["CONTROLLER_PYAPI_MODULE_FILTER"],
        values["CONTROLLER_PYAPI_PIDFILE"],
    )


global_args = {}


def parse_args(cli_args: Optional = None) -> tuple:
    """
    Parse command line arguments.

    :param cli_args: List of command line arguments
    :type cli_args: list
    :return: Tuple with configuration
    :rtype: tuple

    """
    global global_args

    default_mpath = "/usr/local/share/controller/modules"
    default_sockpath = "/usr/local/var/run/controller/controller.sock"
    default_pidfile = "/usr/local/var/run/controller/clixon_server.pid"
    default_log = "s"
    default_profile = "/tmp/clixon_server.prof"
    conf_mpath = None

    parser = argparse.ArgumentParser(description="clixon PyAPI")
    parser.add_argument(
        "-f", "--configfile", help="Clixon controller configuration file"
    )
    parser.add_argument(
        "-E",
        "--configdir",
        help="Clixon configuration directory, overrides CLICON_CONFIGDIR",
    )
    parser.add_argument("-m", "--modulepaths", action="append", help="Modules path")
    parser.add_argument(
        "-e",
        "--modulefilter",
        default="",
        help="Comma separated list of modules to exclude",
    )
    parser.add_argument(
        "-d", "--debug", action="store_true", help="Enable verbose debug logging"
    )
    parser.add_argument(
        "-x",
        "--xml",
        action="store_true",
        help="Log the XML of every message sent and read (requires -d)",
    )
    parser.add_argument(
        "-s", "--sockpath", default=default_sockpath, help="Clixon socket path"
    )
    parser.add_argument(
        "-p", "--pidfile", default=default_pidfile, help="Pidfile for Python server"
    )
    parser.add_argument("-P", "--pp", action="store_true", help="Prettyprint XML")
    parser.add_argument(
        "-l",
        "--log",
        choices=["s", "o"],
        default=default_log,
        help="Log on (s)yslog, std(o)ut",
    )
    parser.add_argument(
        "--profile",
        nargs="?",
        const=default_profile,
        default=None,
        metavar="FILE",
        help=f"Profile with cProfile and write stats to FILE on exit "
        f"(default: {default_profile})",
    )
    parser.add_argument("-V", "--version", action="store_true", help="Print version")
    parser.add_argument("remaining", nargs=argparse.REMAINDER)
    args = parser.parse_args(cli_args)

    if args.version:
        print(__version__)
        sys.exit(0)

    if args.configfile:
        sockpath, conf_mpath, modulefilter, pidfile = __parse_config(
            args.configfile, configdir=args.configdir
        )
        args.sockpath = sockpath

        if conf_mpath:
            if not args.modulepaths:
                args.modulepaths = []
            for path in conf_mpath:
                if os.path.normpath(path) in args.modulepaths:
                    continue
                args.modulepaths.extend(conf_mpath)

        args.modulefilter = modulefilter
        args.pidfile = pidfile

    if args.modulepaths is None and conf_mpath is None:
        args.modulepaths = [default_mpath]

    if not all(map(os.path.exists, args.modulepaths)):
        print(f"Module path {args.modulepaths} does not exist")
        sys.exit(0)

    if args.configfile is not None and not os.path.exists(args.configfile):
        print(f"Configuration file {args.configfile} does not exist")
        sys.exit(0)

    global_args = vars(args)

    return (
        args.sockpath,
        args.modulepaths,
        args.modulefilter,
        args.pidfile,
        args.pp,
        args.log,
        args.debug,
    )


def get_logger() -> logging.Logger:
    """
    Get logger.

    :return: Logger
    :rtype: logging.Logger

    """

    log = get_arg("log")
    debug = get_arg("debug")

    logger = get_log_factory(log, debug)

    return logger


def get_sockpath() -> str:
    """
    Get socket path.

    :return: Socket path
    :rtype: str

    """

    return get_arg("sockpath")


def get_prettyprint() -> bool:
    """
    Get prettyprint flag.

    :return: Prettyprint flag
    :rtype: bool

    """

    return get_arg("pp")


def get_arg(opt: str):
    """
    Get CLI argument.

    :param opt: Key of option to get.
    :type opt: str
    :return: Value of key
    :rtype: str

    """

    if "sphinx-build" in sys.argv[0]:
        return

    if "NO_CLIXON_ARGS" in os.environ:
        return

    if opt in ["sockpath", "modulepaths", "modulefilter", "pidfile"]:
        __update_from_configfile(opt)

    if opt in global_args.keys():
        return global_args.get(opt)
    elif sys.argv[1:]:
        parse_args(sys.argv[1:])
        return global_args.get(opt)
