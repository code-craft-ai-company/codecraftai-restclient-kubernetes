"""
    .. module:: apiobject
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: :class:`ApiObject` — a dict that is also attribute
               addressable, so API-server JSON reads like the object model
               callers are used to.

    The Kubernetes API server returns JSON whose field names are camelCase
    (``gitVersion``, ``creationTimestamp``).  Code written against the
    official SDK reads snake_case attributes (``git_version``).  An
    :class:`ApiObject` answers BOTH — ``obj["gitVersion"]``,
    ``obj.gitVersion`` and ``obj.git_version`` all resolve — so a consumer
    can migrate off the SDK without rewriting every field access, and new
    code can use whichever spelling reads better.

    A payload field named like a ``dict`` method (``items`` above all) wins
    on attribute access.  When its value is a list or an object it is
    returned as a CALLABLE list / :class:`ApiObject` subclass
    (:class:`ApiFieldList`, :class:`ApiFieldObject`), so ``obj.items`` is
    the data and ``obj.items()`` still runs ``dict.items`` — which is the
    call ``json.dumps`` and the other standard-library protocols make on a
    ``dict`` subclass.  Copying, pickling and YAML dumping are implemented
    on ``dict.items(self)`` and never go through the attribute.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


import copy

from typing import Any, Dict, Iterable, List

import yaml


def _camel_to_snake(name: str) -> str:
    """
        Convert a camelCase field name to snake_case.

        :param name: The camelCase name.

        :returns: The snake_case equivalent.
    """
    characters: List[str] = []
    for character in name:
        if character.isupper() is True:
            if len(characters) > 0:
                characters.append("_")
            characters.append(character.lower())
        else:
            characters.append(character)
    rtnval = "".join(characters)
    return rtnval


def _normalize_name(name: str) -> str:
    """
        Reduce a field name to a spelling-insensitive form, so ``pod_ip``
        matches ``podIP`` and ``container_id`` matches ``containerID``.

        :param name: The field name, in wire or snake_case spelling.

        :returns: The name without underscores, lower-cased.
    """
    rtnval = name.replace("_", "").lower()
    return rtnval


def wrap_api_value(value: Any) -> Any:
    """
        Wrap a decoded JSON value so nested objects are attribute
        addressable.

        :param value: The decoded JSON value.

        :returns: An :class:`ApiObject` for dicts, a list of wrapped values
            for lists, or the value unchanged.
    """
    if isinstance(value, dict) is True:
        rtnval = ApiObject(value)
        return rtnval
    if isinstance(value, list) is True:
        rtnval = [wrap_api_value(item) for item in value]
        return rtnval
    rtnval = value
    return rtnval


class ApiFieldList(list):
    """
        The list value of a field whose name is also a ``dict`` method
        (the ``items`` of a Kubernetes list response), as returned by
        attribute access on an :class:`ApiObject`.

        It IS the list — ``response.items[0]``, ``len(response.items)`` and
        iteration read the field — and it is also callable: calling it runs
        the ``dict`` method of the same name on the owning object, so
        ``response.items()`` keeps returning the mapping's items view for
        ``json.dumps`` and any other code that treats the owner as a
        ``dict``.  A copy or a pickle of it is a plain ``list``.
    """

    def __init__(self, values: Iterable[Any], *, owner: dict,
                 method_name: str) -> None:
        """
            Initialize the field list.

            :param values: The (already wrapped) field values.
            :param owner: The :class:`ApiObject` the field was read from.
            :param method_name: The name of the ``dict`` method the field
                shadows; calling the list runs it on ``owner``.

            :returns: ``None``
        """
        list.__init__(self, values)
        self._owner = owner
        self._method_name = method_name
        return

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        """
            Run the shadowed ``dict`` method on the owning object.

            :param args: Positional arguments for the ``dict`` method.
            :param kwargs: Keyword arguments for the ``dict`` method.

            :returns: Whatever the ``dict`` method returns.
        """
        method = getattr(dict, self._method_name)
        rtnval = method(self._owner, *args, **kwargs)
        return rtnval

    def __reduce_ex__(self, protocol: int) -> tuple:
        """
            Reduce to a plain ``list`` of the same values, so a copy or a
            pickle of the field does not drag the owning object along.

            :param protocol: The pickle protocol (unused).

            :returns: The reduce tuple ``(list, (), None, <value iterator>)``.
        """
        rtnval = (list, (), None, iter(self))
        return rtnval


def _wrap_shadowing_field(*, owner: dict, name: str, value: Any) -> Any:
    """
        Wrap the value of a payload field whose name is also a ``dict``
        method, so the attribute is the data AND can still be called as the
        method.

        :param owner: The :class:`ApiObject` the field belongs to.
        :param name: The field name, which is also the ``dict`` method name.
        :param value: The raw field value.

        :returns: An :class:`ApiFieldObject` for a dict, an
            :class:`ApiFieldList` of wrapped values for a list, or the value
            unchanged.  A scalar or ``null`` cannot be made callable, so for
            such a value the ``dict`` method stays unreachable through the
            attribute (use ``dict.<name>(obj)``).
    """
    if isinstance(value, dict) is True:
        rtnval = ApiFieldObject(value, owner=owner, method_name=name)
        return rtnval
    if isinstance(value, list) is True:
        wrapped = [wrap_api_value(item) for item in value]
        rtnval = ApiFieldList(wrapped, owner=owner, method_name=name)
        return rtnval
    rtnval = value
    return rtnval


class ApiObject(dict):
    """
        A ``dict`` of API-server JSON that is also attribute addressable.

        Attribute lookup accepts the wire spelling (``gitVersion``) and the
        snake_case spelling (``git_version``), including the SDK's spelling
        of acronym fields (``pod_ip`` for ``podIP``).  A missing field returns
        ``None`` rather than raising, matching how the SDK's optional
        fields behave and keeping ``getattr(obj, "field", None)`` guards in
        consumer code correct.

        Kubernetes list responses carry their contents under ``items`` —
        which collides with ``dict.items``.  The API field WINS on attribute
        access, because ``response.items`` reading the resource list is the
        whole point and is what SDK-era consumer code expects.  The value
        comes back as a callable list (:class:`ApiFieldList`) or callable
        object (:class:`ApiFieldObject`), so ``response.items()`` still
        answers as the mapping method — ``json.dumps(response)`` depends on
        that — and the method also remains reachable as :meth:`dict_items`
        and by the usual ``dict.items(obj)`` spelling.

        ``copy.copy``, ``copy.deepcopy``, ``pickle`` and ``yaml.dump`` /
        ``yaml.safe_dump`` are supported directly (they are built on
        ``dict.items(self)``), and a YAML dump is a plain mapping.
    """

    # Field names whose API meaning must win over an inherited dict method.
    _SHADOWING_FIELDS = ("items", "keys", "values", "copy", "get",
                         "update", "clear", "pop")

    def __getattribute__(self, name: str) -> Any:
        """
            Resolve attribute access, letting API fields shadow the dict
            methods they collide with.

            :param name: The attribute name.

            :returns: The field value when the name is a shadowing API
                field present in the payload (a list or object value is
                callable and delegates to the ``dict`` method of that
                name), otherwise normal attribute resolution.
        """
        if name in ApiObject._SHADOWING_FIELDS:
            if dict.__contains__(self, name) is True:
                rtnval = _wrap_shadowing_field(
                    owner=self, name=name, value=dict.__getitem__(self, name))
                return rtnval
        rtnval = object.__getattribute__(self, name)
        return rtnval

    def dict_items(self):
        """
            Return the underlying mapping's items view.

            Provided because ``items`` is also a Kubernetes list field and
            the API meaning wins on attribute access.

            :returns: The mapping items view.
        """
        rtnval = dict.items(self)
        return rtnval

    def __getattr__(self, name: str) -> Any:
        """
            Resolve a field by attribute access.

            :param name: The field name, in wire or snake_case spelling.

            :returns: The wrapped field value, or ``None`` when absent.
        """
        if name in self:
            rtnval = wrap_api_value(self[name])
            return rtnval

        for key in dict.keys(self):
            if _camel_to_snake(key) == name:
                rtnval = wrap_api_value(self[key])
                return rtnval

        # Acronym-bearing wire names (``podIP``, ``clusterIP``, ``podCIDR``,
        # ``containerID``) do not convert to the SDK's snake_case spelling
        # (``pod_ip``) letter by letter, so match on a spelling-insensitive
        # form as well.
        wanted = _normalize_name(name)
        for key in dict.keys(self):
            if _normalize_name(key) == wanted:
                rtnval = wrap_api_value(self[key])
                return rtnval

        rtnval = None
        return rtnval

    def __setattr__(self, name: str, value: Any) -> None:
        """
            Set a field by attribute assignment.

            :param name: The field name.
            :param value: The value to store.

            :returns: ``None``
        """
        self[name] = value
        return

    def as_dict(self) -> Dict[str, Any]:
        """
            Return the underlying plain dictionary.

            :returns: The wire-shaped dictionary.
        """
        rtnval = {key: dict.__getitem__(self, key)
                  for key in dict.keys(self)}
        return rtnval

    def _plain_type(self) -> type:
        """
            The class a copy or an unpickled instance of this object is
            built as.  It is called with no arguments.

            :returns: The object's own class.
        """
        rtnval = type(self)
        return rtnval

    def __reduce_ex__(self, protocol: int) -> tuple:
        """
            Reduce the object for ``pickle`` (and anything else that uses
            the reduce protocol).

            The inherited reduction calls ``self.items()``, which is the API
            field on a list response, so the contents are handed over from
            ``dict.items(self)`` instead.

            :param protocol: The pickle protocol (unused).

            :returns: The reduce tuple
                ``(<class>, (), None, None, <items iterator>)``.
        """
        plain_type = self._plain_type()
        rtnval = (plain_type, (), None, None, iter(dict.items(self)))
        return rtnval

    def __copy__(self) -> "ApiObject":
        """
            Return a shallow copy (``copy.copy``).

            :returns: A new object of the same class sharing the values.
        """
        plain_type = self._plain_type()
        rtnval = plain_type()
        for key, value in dict.items(self):
            dict.__setitem__(rtnval, key, value)
        return rtnval

    def __deepcopy__(self, memo: Dict[int, Any]) -> "ApiObject":
        """
            Return a deep copy (``copy.deepcopy``).

            :param memo: The ``copy.deepcopy`` memo dictionary.

            :returns: A new object of the same class with copied values.
        """
        plain_type = self._plain_type()
        rtnval = plain_type()
        memo[id(self)] = rtnval
        for key, value in dict.items(self):
            dict.__setitem__(rtnval, copy.deepcopy(key, memo),
                             copy.deepcopy(value, memo))
        return rtnval


class ApiFieldObject(ApiObject):
    """
        The object value of a field whose name is also a ``dict`` method
        (for example the ``items`` schema of a CRD property), as returned
        by attribute access on an :class:`ApiObject`.

        It IS the object — attribute and subscript access read its fields —
        and it is also callable: calling it runs the ``dict`` method of the
        same name on the owning object.  A copy or a pickle of it is a plain
        :class:`ApiObject`.
    """

    def __init__(self, value: dict, *, owner: dict, method_name: str) -> None:
        """
            Initialize the field object.

            :param value: The raw field value.
            :param owner: The :class:`ApiObject` the field was read from.
            :param method_name: The name of the ``dict`` method the field
                shadows; calling the object runs it on ``owner``.

            :returns: ``None``
        """
        dict.__init__(self, value)
        # ApiObject.__setattr__ stores payload fields, so the two references
        # go straight to the instance dictionary.
        object.__setattr__(self, "_field_owner", owner)
        object.__setattr__(self, "_field_method_name", method_name)
        return

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        """
            Run the shadowed ``dict`` method on the owning object.

            :param args: Positional arguments for the ``dict`` method.
            :param kwargs: Keyword arguments for the ``dict`` method.

            :returns: Whatever the ``dict`` method returns.
        """
        owner = object.__getattribute__(self, "_field_owner")
        method_name = object.__getattribute__(self, "_field_method_name")
        method = getattr(dict, method_name)
        rtnval = method(owner, *args, **kwargs)
        return rtnval

    def _plain_type(self) -> type:
        """
            A copy or an unpickled instance is a plain :class:`ApiObject`:
            the link to the owning object is not carried over.

            :returns: :class:`ApiObject`.
        """
        rtnval = ApiObject
        return rtnval


def _represent_api_object(dumper: Any, data: ApiObject) -> Any:
    """
        YAML representer: an :class:`ApiObject` dumps as a plain mapping.

        :param dumper: The YAML dumper.
        :param data: The object being dumped.

        :returns: The YAML mapping node.
    """
    plain = dict(dict.items(data))
    rtnval = dumper.represent_mapping("tag:yaml.org,2002:map", plain)
    return rtnval


def _represent_api_field_list(dumper: Any, data: ApiFieldList) -> Any:
    """
        YAML representer: an :class:`ApiFieldList` dumps as a plain
        sequence.

        :param dumper: The YAML dumper.
        :param data: The list being dumped.

        :returns: The YAML sequence node.
    """
    plain = list(data)
    rtnval = dumper.represent_sequence("tag:yaml.org,2002:seq", plain)
    return rtnval


def _register_yaml_representers() -> None:
    """
        Register the representers on PyYAML's stock dumpers, so
        ``yaml.dump`` and ``yaml.safe_dump`` (and their libyaml variants,
        where PyYAML was built with them) write an :class:`ApiObject` as the
        plain mapping it is rather than as a python-tagged object.

        :returns: ``None``
    """
    for dumper_name in ("Dumper", "SafeDumper", "CDumper", "CSafeDumper"):
        dumper_type = getattr(yaml, dumper_name, None)
        if dumper_type is not None:
            yaml.add_multi_representer(
                ApiObject, _represent_api_object, Dumper=dumper_type)
            yaml.add_multi_representer(
                ApiFieldList, _represent_api_field_list, Dumper=dumper_type)
    return


_register_yaml_representers()
